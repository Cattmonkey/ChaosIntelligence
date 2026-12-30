"""Deployment, shared execution and persistence of learned Chaos modules."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, Framework, LanguageError, RunFailed, Settings, compile_executable
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from tests.test_neural import MODEL, reference
from tests.test_plasticity import AXES, IMPORT, bank, route, task


DEMO = example_path('plasticity').read_text(encoding='utf-8')
NEURAL = 'import "std/neural" as N; '
CAPS = ['memory.read', 'memory.compare_exchange']
REVISE = IMPORT + '''
    await P.revise("modules",input.revision,input.task,initial=input.initial,budget=input.budget)
'''


class InferenceTests(unittest.TestCase):
    def test_batch_validates_every_input_and_reuses_one_model(self):
        inputs = [[0, 0], [.5, -1], [-1, 3], [2, -2]]
        src = NEURAL + 'N.batch(input.model,input.points)'
        expected = [reference(MODEL, x) for x in inputs]
        def predict(model, points):
            return Evaluator().run(src, {'input': dict(model=model, points=points)})
        self.assertEqual(predict(MODEL, inputs), expected)
        self.assertEqual(predict(MODEL, inputs[:1]), expected[:1])
        for bad in ([], inputs*5, inputs+[[1]], inputs+[[1,2,3]], inputs+[[True,0]], inputs+[None]):
            with self.subTest(points=bad), self.assertRaises(LanguageError):
                predict(MODEL, bad)
        with self.assertRaises(LanguageError):
            predict([dict(MODEL[0], activation='invalid')]+MODEL[1:], inputs)

    def test_zero_float_rate_keeps_frozen_parameters_including_integer_types(self):
        src = NEURAL + '''
            let m = [N.dense([[2]],[0])];
            let local = N.train(m,[1],3,0.5,plasticity=[0.0]);
            let sample = {x:[1],y:3};
            let outer = N.reptile(m,{a:[sample,sample]},rate=0.5,step=1,plasticity=[-0.0]);
            [local.model == m, outer.model == m]
        '''
        self.assertEqual(Evaluator().run(src), [True, True])

    def test_multicast_executes_exactly_once_per_needed_network_and_input(self):
        # Observe the evaluator entering predict, independently of reported activity.
        state = bank((1, 0), (0, 1), (4, 4))
        state['routes'].update(both=route(0,1), difference=route(1,0,-1))
        state['generation'] += 2
        calls = []
        def observe(node, env, frames):
            if node[0]=='block' and frames and frames[-1]['name']=='predict' and 'model' in env.values:
                calls.append((env.values['model'], env.values['x']))
        source = IMPORT + 'map(P.readout(input,["0","1","both","difference"]),[[1,2],[3,4]])'
        answer = Evaluator(debug_hook=observe).run(source, {'input': state})
        self.assertEqual(calls, [(m,x) for x in [[1,2],[3,4]] for m in state['modules'][:2]])
        self.assertEqual([r['outputs']['both'] for r in answer],[3,7])

    def test_batched_residual_stays_within_standard_evaluator_budget(self):
        state = bank((1,0),(0,1),(3,0),capacity=4)
        points = AXES+[(1,1),(1,-1),(-1,1),(-1,-1)]
        job = task(1,.5,train=points,holdout=[(2,3),(-3,1)])
        result = Evaluator().run(IMPORT+'await P.learn(input.state,input.task)',
                                 {'input':dict(state=state,task=job)})
        self.assertEqual((result['accepted'],result['operation'],result['updates']),(True,'residual',8))

    def test_meta_policy_dispatches_a_learned_function_and_can_abstain(self):
        source = IMPORT + '''
            import "std/cognition" as C;
            let policy = {schema:1,generation:1,tree:{signal:"ready",
                          yes:{route:"inherit"},no:{route:"abstain"}}};
            fn forbidden(x) { throw "unexpected route" }
            let send = C.bind(policy,{fresh:forbidden,inherit:P.compile(input,"0"),observe:forbidden});
            let a = await send({ready:true},[5,2]);
            let b = await send({ready:false},[5,2]);
            [a.invoked,a.output,b.invoked,b.output]
        '''
        self.assertEqual(Evaluator().run(source, {'input':bank((1,-1))}),[True,3,False,None])

    def test_each_persistent_lesson_matches_the_independent_study(self):
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('lessons',source=DEMO,capabilities=CAPS)
            def run(value):
                return app.start('lessons',1,value,mode='source').result(45)
            self.assertEqual(run('status'),dict(revision=0,tasks=[]))
            cases = ['grow','grow','compose','reuse','compose','residual','capacity']
            for i, operation in enumerate(cases):
                if i == 1:
                    self.assertEqual(run(0),dict(status='conflict',revision=1))
                answer = run(i)
                self.assertEqual(answer['operation'],operation)
                self.assertEqual(answer['updates'],4 if i in (0,1,5) else 0)
                self.assertEqual(answer['status'],'retained' if i == 6 else 'stored')
            result = run('status')
            self.assertEqual((result['modules'],result['revision']),(3,6))
            self.assertEqual(result['result'],dict(active=[0,1,2],
                outputs=dict(x=4,y=-2,sum=2,backup=4,diff=6,blend=3)))

    def test_ide_source_graph_and_compiled_bot(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        params = analyze(IMPORT+'P.learn(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params],['state','task','rate','tolerance','budget','plasticity'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('demo',source=DEMO,capabilities=[])
            for name, mode, reason, updates, extra in (
                    (None,'residual','accepted',4,{'blend':3}),
                    ('compose','compose','accepted',0,{'sum':2}),
                    ('reuse','reuse','accepted',0,{'backup':4}),
                    ('budget','budget','budget',0,{}),('reject','reuse','holdout',0,{})):
                with self.subTest(name=name):
                    h = app.start_executable('demo',1,image,name)
                    r = h.result(45)
                    self.assertEqual((r['operation'],r['reason'],r['updates']),(mode,reason,updates))
                    self.assertEqual(r['bot'],'achieved' if extra else 'exhausted')
                    self.assertEqual(r['result']['outputs'],dict(x=4,y=-2,**extra))
                    self.assertEqual(sum(e['type']=='bot.result.committed' for e in h.watch()),1)
                    self.assertEqual(app.start('demo',1,name,mode='source').result(45),r)
                    if name is None:
                        self.assertEqual(app.start('demo',1,name,mode='graph').result(45),r)


class RevisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name)/'modules.sqlite3')
        self.app = Framework(self.path,settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('p',source=REVISE,capabilities=CAPS)

    def run_task(self, revision, job, initial=None, budget=4, app=None, project='p'):
        request = dict(revision=revision,task=job,initial=initial,budget=budget)
        return (app or self.app).start(project,1,request,mode='source').result(45)

    def test_restart_then_reuse_persists_only_checked_weights_and_routes(self):
        bad = task(1,0)
        bad['holdout'][0]['y'] = 99
        rejected = self.run_task(0,bad,bank())
        self.assertEqual((rejected['status'],rejected['reason']),('retained','holdout'))
        self.assertFalse(self.app._store.memory_read('p','modules')['exists'])
        first = self.run_task(0,task(1,0,'0'),bank())
        self.assertEqual(first['state'],bank((1,0)))
        self.app.close()
        with Framework(self.path,settings=Settings(':memory:')) as new:
            result = self.run_task(1,task(1,0,'copy'),budget=0,app=new)
            self.assertEqual((result['status'],result['revision'],result['operation']),('stored',2,'reuse'))
            expected = bank((1,0))
            expected.update(generation=2,routes={'0':route(0),'copy':route(0)})
            self.assertEqual(new._store.memory_get('p','modules'),expected)
            rejected = self.run_task(2,bad,app=new)
            self.assertEqual((rejected['status'],rejected['revision']),('retained',2))
            self.assertEqual(new._store.memory_get('p','modules'),expected)

    def test_stale_version_and_concurrent_write_never_replace_the_winner(self):
        store = self.app._store
        other = bank((0,1))
        save = store.memory_compare_exchange
        def race(project_id,key,revision,value):
            store.memory_put(project_id,key,other)
            return save(project_id,key,revision,value)
        with patch.object(store,'memory_compare_exchange',side_effect=race) as cas:
            for _ in range(2):
                conflict = self.run_task(0,task(1,0),bank())
                self.assertEqual(conflict,dict(status='conflict',revision=1))
            cas.assert_called_once()
        self.assertEqual(store.memory_get('p','modules'),other)
        with self.assertRaises(RunFailed):
            self.run_task(1,task(1,0),bank())

    def test_authority_and_initial_state_checked_before_publishing(self):
        for initial in (None,bank((1,0))):
            with self.assertRaises(RunFailed):
                self.run_task(0,task(1,0),initial)
        self.app.create_project('reader',source=REVISE,capabilities=CAPS[:1])
        with self.assertRaisesRegex(RunFailed,'memory.compare_exchange'):
            self.run_task(0,task(1,0),bank(),project='reader')
        self.assertFalse(self.app._store.memory_read('reader','modules')['exists'])
