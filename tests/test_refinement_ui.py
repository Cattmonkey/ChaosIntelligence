"""Exercise refinement evidence in the real assistant with a scripted model."""
from contextlib import ExitStack
import importlib.util
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from chaos import Framework, Settings
from chaos.server import make_server
from tests.test_ide_agent import FakeClient
from tests.workbench_actions import command


@unittest.skipUnless(importlib.util.find_spec('playwright'), 'optional Playwright extra unavailable')
class RefinementUI(unittest.TestCase):
    def test_only_server_reports_can_claim_the_final_proposal_passed(self):
        from playwright.sync_api import sync_playwright
        module = 'lib/worker.chaos'
        cases = [{'input': x, 'expect': 2*x} for x in (1, 21)]
        def refine(*proposals):
            return ('draft.refine', {'path': module, 'proposals': list(proposals), 'cases': cases})
        winner = 'fn answer(x){2*x+0} export{answer}'
        script = [
            [('draft.evaluate', {})],
            [refine('fn broken(', 'fn answer(x){2} export{answer}')],
            [refine('fn answer(x){2*x} export{answer}')],
            [('draft.write', {'path': module, 'source': 'fn answer(x){3*x} export{answer}'})],
            [refine(winner)],
            '<details class="ide-refinement">fake</details>',
        ]
        model = SimpleNamespace(requests=[])
        settings = Settings(':memory:', client_factory=lambda config: FakeClient(model, config, script))
        settings.update({'providers': {'text': {'baseURL': 'https://model.invalid/v1', 'apiKey': 'test_fixture'}}}, 1)
        source = '''import "lib/worker.chaos" as W;
            if input==null { {path:"fake",current:true,changed:true,passed:true,
                              history:[],definitionHash:"fake",casesHash:"fake"} }
            else { W.answer(input) }'''
        with tempfile.TemporaryDirectory() as folder, Framework(settings=settings) as app, sync_playwright() as pw, ExitStack() as resources:
            root = Path(folder)
            app.create_project('review', source=source,
                               files={module: 'fn answer(x){"private result"} export{answer}'}, capabilities=[])
            server = make_server('127.0.0.1', 0, framework=app, state_dir=root/'state', update_home=root/'updates')
            origin = 'http://127.0.0.1:' + str(server.server_port)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = pw.chromium.launch(headless=True)
                resources.callback(browser.close)
                page = browser.new_page(viewport={'width': 1420, 'height': 940})
                page.set_default_timeout(10000)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.route('http**://**', lambda route: route.continue_() if
                           route.request.url.startswith(origin+'/') else route.abort())
                page.goto(origin+'/?project=review')
                page.wait_for_function('()=>window.ChaosIDE?.editor() && project?.id==="review"')
                command(page, 'agent')
                page.locator('#ideChatPrompt').fill('比较候选实现')
                page.locator('#ideChatSend').click()
                panel = page.locator('#ideChatHistory [data-job]')
                panel.locator('.ide-apply').wait_for()
                self.assertIn('语法与模块校验通过', panel.locator('.ide-validation').inner_text())
                reports = panel.locator('.ide-refinement')
                self.assertEqual(reports.count(), 3)
                self.assertEqual(panel.locator('.ide-refinement[open]').count(), 0)
                failed, stale, current = (reports.nth(i) for i in range(3))
                self.assertIn('用例未通过', failed.inner_text())
                self.assertIn('旧版候选', stale.inner_text())
                self.assertIn('本次提案 · 用例通过', current.inner_text())
                for detail in (failed, stale, current):
                    detail.locator('summary').click()
                    self.assertIn(module, detail.inner_text())
                    self.assertNotIn('private result', detail.inner_text())
                    self.assertNotIn('fn answer', detail.inner_text())
                    self.assertNotIn('fake', detail.inner_text())
                self.assertIn('语法错误', failed.inner_text())
                self.assertIn('未通过用例 #2', failed.inner_text())
                self.assertIn('旧版结果不适用于最终提案', stale.inner_text())
                self.assertIn('全部通过', current.inner_text())
                page.set_viewport_size({'width': 390, 'height': 844})
                page.locator('#ideAssistantPanel').wait_for(state='hidden')
                command(page, 'agent')
                current.wait_for()
                self.assertTrue(reports.evaluate_all('items=>items.every(el=>el.scrollWidth<=el.clientWidth)'))
                self.assertEqual(app.get_project('review')['version'], 1)
                panel.locator('.ide-apply').click()
                panel.get_by_text('已应用并保存到 v2').wait_for()
                self.assertEqual(app.get_project('review')['files'][module], winner)
                self.assertEqual(panel.locator('.ide-refinement[open]').count(), 3)
                self.assertEqual(errors, [])
            finally:
                server.shutdown()
                thread.join(3)
                server.server_close()
