"""Offline editor contract and projection tests. No VM or NOCA process involved."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from chaos.computer_schema import configuration_schema, validate_action
from chaos.ide_language import analyze
from chaos.language import Parser

ROOT = Path(__file__).resolve().parents[1]


class NocaEditorTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node unavailable')
    def test_viewport_edges_and_generated_chaos(self):
        script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
global.window={};global.document={querySelector:()=>null};
for(const name of ['json','computers'])vm.runInThisContext(fs.readFileSync('web/'+name+'.js','utf8'));
const c=window.ChaosComputerContracts,schema=JSON.parse(fs.readFileSync(0,'utf8'));
const o={backend:'registered',actions:['point','terminal'],image:{},viewport:{width:1920,height:1080}};
const actions=o=>c.variants(schema,o).map(v=>v.properties.action.const);
assert.deepStrictEqual(actions(o),['point','terminal']);
assert.deepStrictEqual(actions({...o,actions:[]}),[]);
assert.deepStrictEqual(actions({...o,image:null}),['terminal']);
assert(!actions({...o,actions:undefined}).includes('terminal'));
assert(!actions({...o,backend:'browser'}).includes('point'));
const preview={width:800,height:450},box={left:80,top:5,width:640,height:360};
const pick=(clientX,clientY,image=preview,obs=o)=>c.previewPoint(obs,image,box,{clientX,clientY});
assert.deepStrictEqual(pick(80,5),{x:0,y:0});
assert.deepStrictEqual(pick(400,185),{x:960,y:540});
assert.deepStrictEqual(pick(719.99,364.99),{x:1919,y:1079});
for(const [x,y] of [[79,5],[80,4],[720,5],[80,365]])assert.strictEqual(pick(x,y),null);
assert.strictEqual(pick(90,10,{width:800,height:455}),null);
assert.strictEqual(pick(90,10,preview,{...o,actions:[]}),null);
const point=c.snippet({action:'point',x:1777,y:994},o);
assert(point.includes('x: Int, y: Int'));assert(!/1777|994/.test(point));
const terminal=c.snippet({action:'terminal',recipe:'build.debug-1'},o);
assert(terminal.includes('build.debug-1'));
process.stdout.write(JSON.stringify([point,terminal]));
"""
        result = subprocess.run([shutil.which('node'), '-e', script], cwd=ROOT, text=True,
                                capture_output=True, timeout=15, input=json.dumps(configuration_schema()))
        self.assertEqual(result.returncode, 0, result.stderr)
        for source in json.loads(result.stdout):
            Parser(source).program()
            self.assertEqual(analyze(source)['diagnostics'], [])

    @unittest.skipUnless(importlib.util.find_spec('playwright'), 'optional Playwright unavailable')
    def test_scaled_pick_is_draft_only_and_terminal_is_text(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(offline=True, viewport={'width': 910, 'height': 850})
                errors = []
                page.on('pageerror', lambda e: errors.append(str(e)))
                page.set_default_timeout(5000)
                page.set_content('<div id="sourceView"><div class="source-actions"></div></div>')
                page.add_style_tag(path=ROOT/'web/computers.css')
                page.evaluate("""schema=>{
                  window.project={id:'lab',version:1,files:{}};
                  window.EventSource=class {close(){}};
                  const canvas=document.createElement('canvas');canvas.width=400;canvas.height=200;
                  const image={width:400,height:200,mimeType:'image/png',data:canvas.toDataURL().split(',')[1]};
                  const row=(id,actions)=>({id,projectId:'lab',kind:'observation',sourceVersion:1,status:'completed',
                    data:{backend:'registered',binding:id,profile:'noca-lite/0.0.2',actions,viewport:{width:1600,height:800},
                      cursor:null,image:{preview:{}},targets:[{ref:'t',tag:'box',text:'sample',bbox:{x:0,y:0,width:1600,height:800}}],
                      terminal:{recipe:'demo',success:false,returnCode:7,output:'<b>error</b>',truncated:true}}});
                  const items=[row('viewer',[]),row('worker',['point','terminal','input'])];
                  window.posts=[];
                  window.fetch=async(path,opts)=>{
                    let body;
                    if(opts.method==='POST'){posts.push([path,JSON.parse(opts.body)]);body=posts.at(-1)[1].spec;}
                    else if(path.endsWith('/schema'))body=schema;
                    else if(path.includes('/computer-sessions'))body={items:[],hasMore:false};
                    else if(path.includes('/image?'))body=image;
                    else body={items,nextCursor:null};
                    return new Response(JSON.stringify(body));
                  };
                }""", configuration_schema())
                for name in ['json', 'computers']:
                    page.add_script_tag(path=ROOT/'web'/f'{name}.js')
                page.evaluate('ChaosComputers.open()')
                self.assertIn('worker', page.locator('.computer-summary').text_content())
                self.assertIn('执行失败 · 退出码 7 · 输出已截断', page.locator('.computer-evidence').text_content())
                self.assertEqual(page.locator('.computer-evidence > pre').text_content(), '<b>error</b>')
                self.assertEqual(page.locator('.computer-evidence b').count(), 0)
                select = page.get_by_label('动作类型')
                self.assertEqual(select.input_value(), 'point')
                preview = page.locator('.computer-picking img')
                preview.scroll_into_view_if_needed()
                box = preview.bounding_box()
                # Full-viewport semantic target must not swallow a pick made in point mode.
                page.mouse.click(box['x']+box['width']*.25, box['y']+box['height']*.75)
                x, y = (int(page.locator(f'[data-field="{a}"]').input_value()) for a in ('x', 'y'))
                self.assertLess(abs(x-400), 5)
                self.assertLess(abs(y-600), 5)
                self.assertEqual(page.evaluate('posts'), [])
                self.assertEqual(page.locator('circle[data-point]').count(), 1)
                validate = page.get_by_role('button', name='校验并生成源码')
                validate.click()
                page.get_by_role('button', name='导入模块草稿', disabled=False).wait_for()
                self.assertIn('x: Int, y: Int', page.get_by_label('动作函数源码').input_value())
                select.select_option('terminal')
                self.assertEqual(page.locator('circle[data-point]').count(), 0)
                field = page.get_by_label('预设任务名')
                field.fill('raw command')
                validate.click()
                self.assertEqual(len(page.evaluate('posts')), 1)
                field.fill('demo')
                validate.click()
                page.get_by_role('button', name='导入模块草稿', disabled=False).wait_for()
                self.assertIn('demo', page.get_by_label('动作函数源码').input_value())
                posts = page.evaluate('posts')
                self.assertEqual(len(posts), 2)
                for path, body in posts:
                    self.assertEqual(path, '/api/v1/computers/validate')
                    self.assertTrue(body['registered'])
                    validate_action(body['spec'], registered=True)
                page.locator('[data-record-id="viewer"]').click()
                self.assertIn('只读观察', page.locator('.computer-editor').text_content())
                self.assertEqual(page.locator('.computer-editor :is(select,input,button), [data-target-ref]').count(), 0)
                page.locator('.computer-image-frame img').click()
                self.assertEqual(page.evaluate('posts'), posts)
                self.assertEqual(page.locator('circle[data-point]').count(), 0)
                self.assertEqual(errors, [])
            finally:
                browser.close()
