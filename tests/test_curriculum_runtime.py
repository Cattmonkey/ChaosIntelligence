"""Exercise native scheduling, Process checkpoints, the IDE and CLI bank."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, RunFailed, Settings, compile_executable
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from tests.test_curriculum import IMPORT, observations, holdouts
from tests.test_plasticity import bank
from tests.test_plasticity_runtime import CAPS
from tests.test_process_integration import definition, wait_for


DEMO = example_path('curriculum').read_text(encoding='utf-8')
SAVE = IMPORT + '''
    fn examine(name) { input.tests[name] }
    await U.revise("course",input.revision,input.rows,examine,[],[],initial=input.initial)
'''
INITIAL = dict(schema=1,turn=0,bank=bank(),history=[])


class CurriculumRuntime(unittest.TestCase):
    def test_scheduled_reads_preserve_input_order(self):
        source = IMPORT + '''
            async fn observe(p) {
              if p[0] == 1 { await sleep(0.02) } else { null };
              {gain:2*p[0]}
            }
            await U.collect([[1],[-1],[0]],observe)
        '''
        self.assertEqual(Evaluator().run(source),[
            dict(x=[x],signals=dict(gain=2*x)) for x in (1,-1,0)])
        for expr in ('[[1]]','[[1],true]','[[1],[true]]','[[1],[1,2]]'):
            with self.subTest(expr=expr), self.assertRaises(LanguageError):
                Evaluator().run(IMPORT+'await U.collect('+expr+',fn(p){ {x:1} })')
        with self.assertRaises(LanguageError):
            Evaluator().run(IMPORT+'await U.collect([[1],[2]],fn(p){ 3 })')

    def test_invalid_points_do_not_reach_the_observer(self):
        from chaos.language import Native
        source = IMPORT + '''
            fn examine(name) { throw "not expected" }
            let run = U.controller(sensor,examine,[],[]);
            await run(input)
        '''
        for points in ([[1],[2]], [[1,0],[1.0,-0.0]], [[1,0],[2**53,0]], [[1,0],[True,1]]):
            calls = []
            e = Evaluator()
            sensor = Native('sensor',lambda p: calls.append(p) or {'x':p[0]},e)
            data = dict(state=INITIAL,input=points)
            with self.subTest(points=points), self.assertRaises(LanguageError):
                e.run(source,{'input':data,'sensor':sensor})
            self.assertEqual(calls,[])

    def test_process_observes_through_an_agent_and_resumes_after_mastery(self):
        seen, exams = [], []
        def measure(request, context):
            seen.append(request.input)
            x, y = request.input
            return Final(dict(x=x) if len(seen) <= 8 else dict(x=x,y=y))
        def examine(request, context):
            exams.append(request.input)
            return Final(holdouts(x=(1,0), y=(0,1))[request.input])
        registry = Registry()
        registry.register_provider(ProviderSpec('local.measure',measure))
        registry.register_provider(ProviderSpec('local.examine',examine))
        src = IMPORT + '''
            agent observe { provider:"local.measure",tools:[] }
            agent examine { provider:"local.examine",tools:[] }
            let step = U.controller(observe,examine,[[2,0],[0,2]],[[1,1]]);
            export {step};
        '''
        points = [[1,0],[-1,0],[0,1],[0,-1]]
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/'process.db')
            def connect():
                return Framework(path,settings=Settings(':memory:'),registry=registry)
            def send(n):
                app.send_process('p','dot',points,message_id='read'+str(n))
                r = wait_for(app,predicate=lambda p:p['turn']==n,timeout=25)
                self.assertEqual(r['status'],'waiting')
                return r
            with connect() as app:
                app.create_project('p',source='throw "unexpected bootstrap"',files={'dot.chaos':src},
                                   capabilities=['process.manage'])
                app.create_process('p',1,'dot',definition(),state=INITIAL)
                first = wait_for(app,timeout=20)
                self.assertEqual((first['output']['reason'],seen),('waiting',[]))
                learned = send(2)
                self.assertEqual(learned['output']['name'],'x')
                ready = send(3)
                self.assertEqual(ready['output']['reason'],'mastered')
                self.assertEqual(ready['state'],learned['state'])
            with connect() as app:
                next_step = send(4)
                self.assertEqual((next_step['output']['name'],next_step['output']['turn']),('y',2))
                self.assertEqual(next_step['state']['bank']['generation'],2)
            self.assertEqual(exams,['x','y'])
            self.assertCountEqual(seen,points*3)

    def test_ide_and_compiled_bot_match_source_and_graph(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        for name, args in [('step','state rows examine probes review budget rate search'),
                           ('controller','observe examine probes review budget rate search'),
                           ('revise','key expected rows examine probes review initial budget rate search'),
                           ('explore','state rows examine capacity limit')]:
            params = analyze(IMPORT+'U.'+name+'(')['signatureHelp']['parameters']
            self.assertEqual([p['name'] for p in params],args.split())
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('demo',source=DEMO,capabilities=[])
            for value, reason in [(None,'accepted'),('all','holdout')]:
                handle = app.start_executable('demo',1,image,value)
                result = handle.result(45)
                self.assertEqual((result['reason'],result['updates']),(reason,4))
                self.assertEqual(sum(e['type']=='bot.result.committed' for e in handle.watch()),1)
                for mode in ('source','graph'):
                    self.assertEqual(app.start('demo',1,value,mode=mode).result(45),result)

    def test_cli_course_persists_rejections_restarts_and_keeps_old_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/'course.db')
            def run(n):
                return app.start('demo',1,n,mode='source').result(45)
            for start, reasons in [(0,['accepted','holdout']), (2,['accepted','accepted','capacity']),
                                   (5,['compacted','accepted','blocked'])]:
                with Framework(path,settings=Settings(':memory:')) as app:
                    if start == 0:
                        app.create_project('demo',source=DEMO,capabilities=CAPS)
                    else:
                        self.assertEqual(run(start-1),dict(status='conflict',revision=start))
                    for n,reason in enumerate(reasons,start):
                        answer = run(n)
                        self.assertEqual((answer['revision'],answer['reason']),(min(n+1,7),reason))
                        if n == 2:
                            self.assertEqual(answer['skipped'],dict(fault='holdout'))
                        if n == 5:
                            self.assertEqual((answer['released'],answer['modules']),(1,2))
                    if start == 5:
                        result = run('status')
                        self.assertEqual(result['result']['outputs'],dict(diff=3,x=5,blend=7,heavy=9))
                        self.assertEqual(len(result['history']),7)


class VersionedCurriculum(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('p',source=SAVE,capabilities=CAPS)
        self.store = self.app._store

    def save(self, revision, initial=None, tests=None, project='p'):
        data = dict(revision=revision,initial=initial,rows=observations(dict(x=(1,0))),
                    tests=tests if tests is not None else holdouts(x=(1,0)))
        return self.app.start(project,1,data,mode='source').result(45)

    def test_conflicts_are_terminal_even_with_distinct_workers(self):
        exchange = self.store.memory_compare_exchange
        other = dict(INITIAL,bank=bank((2,0)))
        def race(project_id, key, revision, value):
            self.store.memory_put(project_id,key,other)
            return exchange(project_id,key,revision,value)
        with patch.object(self.store,'memory_compare_exchange',side_effect=race) as cas:
            self.assertEqual(self.save(0,INITIAL),dict(status='conflict',revision=1))
            self.assertEqual(self.save(0,INITIAL,tests={}),dict(status='conflict',revision=1))
            cas.assert_called_once()
        self.assertEqual(self.store.memory_get('p','course'),other)

    def test_only_completed_decisions_enter_memory(self):
        with self.assertRaises(RunFailed):
            self.save(0)
        with self.assertRaises(RunFailed):
            self.save(0,INITIAL,tests={})
        self.assertFalse(self.store.memory_read('p','course')['exists'])
        self.app.create_project('reader',source=SAVE,capabilities=CAPS[:1])
        with self.assertRaisesRegex(RunFailed,'memory.compare_exchange'):
            self.save(0,INITIAL,project='reader')
        r = self.save(0,INITIAL,tests=holdouts(x=(0,1)))
        self.assertEqual((r['status'],r['reason'],r['accepted']),('stored','holdout',False))
        self.assertEqual(r['state']['bank'],INITIAL['bank'])
        self.assertEqual(set(r['state']),{'schema','turn','bank','history'})
        self.assertEqual(set(r['state']['history'][0]),{'name','generation','budget','reason'})
        with self.assertRaises(RunFailed):
            self.save(1,INITIAL)
        paused = self.save(1,tests={})
        self.assertEqual((paused['status'],paused['revision'],paused['reason']),('retained',1,'blocked'))
