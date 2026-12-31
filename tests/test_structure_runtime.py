"""The same structure proposal must survive real Bot and Process boundaries."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import (Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, Settings,
                   compile_executable)
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from tests.test_curriculum import IMPORT
from tests.test_plasticity_runtime import CAPS
from tests.test_process_integration import definition, wait_for
from tests.test_structure import projections, window, samples, product, NAME


DEMO = example_path('structure').read_text(encoding='utf-8')
PLAN = IMPORT + 'U.plan(input.state,input.rows,search=input.search)'
ADVANCE = IMPORT + '''
    fn examine(name) { input.tests[name] }
    await U.step(input.state,input.rows,examine,[],[],search=input.search)
'''


def checkpoint():
    return dict(schema=1,turn=1,bank=projections(capacity=2),
                history=[dict(name=NAME,budget=4,generation=4,reason='holdout')])


def args():
    return dict(state=checkpoint(),rows=window(points=[(1,1),(1,-1),(-1,1),(-1,-1),(2,0)]),
                search=dict(capacity=3),tests={NAME:samples(product)})


class StructureRuntime(unittest.TestCase):
    def test_opt_in_plan_and_ordinary_first(self):
        values = args()
        self.assertEqual(Evaluator().run(PLAN, {'input':dict(values,search=None)})['reason'],'blocked')
        decision = Evaluator().run(PLAN, {'input':values})
        self.assertEqual((decision['action'],decision['name']),('explore',NAME))
        result = Evaluator().run(ADVANCE, {'input':values})
        self.assertTrue(result['accepted'])
        self.assertEqual(result['action'],decision['action'])
        self.assertEqual((result['architecture']['activation'],result['updates']),('square',0))
        # The existing route wins before any dedicated structure is added.
        values.update(rows=window(lambda x,y:x,'new'),tests={'new':samples(lambda x,y:x)})
        r = Evaluator().run(ADVANCE, {'input':values})
        self.assertEqual((r['operation'],r['state']['bank']['schema']),('reuse',1))
        for opt in [False, 1, dict(capacity=1),dict(widen=True),dict(limit=True),dict(limit=0)]:
            with self.subTest(opt=opt), self.assertRaises(LanguageError):
                Evaluator().run(PLAN,{'input':dict(values,search=opt)})

    def test_quiet_channel_waits_without_starving_a_learnable_channel(self):
        values = args()
        values['rows'] = window(lambda x,y:0)
        idle = Evaluator().run(ADVANCE,{'input':values})
        self.assertEqual((idle['action'],idle['tried'],idle['state']),('retain',0,values['state']))
        values['state']['history'].append(dict(name='active',budget=4,generation=4,reason='training'))
        values['state']['turn'] += 1
        for r in values['rows']:
            r['signals']['active'] = r['x'][0]**2
        values['tests'] = {'active':samples(lambda x,y:x*x)}
        plan = Evaluator().run(PLAN,{'input':values})
        result = Evaluator().run(ADVANCE,{'input':values})
        self.assertEqual((plan['name'],result['name'],result['accepted']),('active','active',True))

    def test_ide_bot_graph_and_executable_agree(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        self.assertEqual([p['name'] for p in analyze('import "std/structure" as S; S.fit(')
                          ['signatureHelp']['parameters']],['columns','targets','limit'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p',source=DEMO,capabilities=[])
            for value, expected in [(None,'accepted'),('reject','holdout')]:
                handle = app.start_executable('p',1,image,value)
                r = handle.result(45)
                self.assertEqual(r['reason'], expected)
                self.assertEqual(r['prediction'], -12 if value is None else None)
                self.assertEqual(sum(e['type']=='bot.result.committed' for e in handle.watch()),1)
                for mode in ('graph','source'):
                    self.assertEqual(app.start('p',1,value,mode=mode).result(45),r)

    def test_structure_conflict_does_not_publish_or_replay(self):
        src = IMPORT + '''
            fn examine(name) { input.tests[name] }
            await U.revise("course",1,input.rows,examine,[],[],search=input.search)
        '''
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p',source=src,capabilities=CAPS)
            store = app._store
            store.memory_put('p','course',checkpoint())
            exchange = store.memory_compare_exchange
            def race(project,key,rev,data):
                self.assertEqual(data['bank']['schema'],2)
                store.memory_put(project,key,checkpoint())
                return exchange(project,key,rev,data)
            with patch.object(store,'memory_compare_exchange',side_effect=race) as cas:
                for value in (args(),dict(args(),tests={})):
                    self.assertEqual(app.start('p',1,value,mode='source').result(45),
                                     dict(status='conflict',revision=2))
                cas.assert_called_once()
            self.assertEqual(store.memory_get('p','course'),checkpoint())

    def test_invalid_bank_is_rejected_before_a_live_observer_runs(self):
        from chaos.language import Native
        src = IMPORT + """
            fn examine(name) { [] }
            let run = U.controller(observe,examine,[],[],search={capacity:3});
            await run({state:input,input:[[1,1],[1,-1]]})
        """
        for field, value in [('schema',2),('routes',{}),('modules',[])]:
            seen = []
            e = Evaluator()
            observer = Native('observe',lambda p: seen.append(p) or {'x':1},e)
            state = checkpoint()
            state['bank'][field] = value
            with self.subTest(field=field),self.assertRaises(LanguageError):
                e.run(src,{'input':state,'observe':observer})
            self.assertEqual(seen,[])

    def test_process_with_agent_examination_restarts_without_relearning(self):
        calls = []
        def provider(request, context):
            calls.append(request.input)
            return Final(samples(product))
        registry = Registry()
        registry.register_provider(ProviderSpec('local.test',provider))
        src = IMPORT + '''
            async fn observe(p) { {target:p[0]*p[1]} }
            agent examine { provider:"local.test",tools:[] }
            let step = U.controller(observe,examine,[],[],search={capacity:3});
            export {step};
        '''
        state = checkpoint()
        state['history'][0]['name'] = 'target'
        with tempfile.TemporaryDirectory() as tmp:
            def connect():
                return Framework(str(Path(tmp)/'db'),settings=Settings(':memory:'),registry=registry)
            def send(turn):
                app.send_process('p','dot',[r['x'] for r in args()['rows']],message_id=str(turn))
                return wait_for(app,predicate=lambda p:p['turn']==turn,timeout=30)
            with connect() as app:
                app.create_project('p',source='throw "bootstrap"',files={'dot.chaos':src},
                                   capabilities=['process.manage'])
                app.create_process('p',1,'dot',definition(),state=state)
                wait_for(app,timeout=25)
                before = send(2)
                event = before['output']
                self.assertEqual((event['action'],event['reason'],event['architecture']['activation']),
                                 ('explore','accepted','square'))
            with connect() as app:
                after = send(3)
                self.assertEqual((after['output']['reason'],after['state']),('mastered',before['state']))
        self.assertEqual(calls,['target'])
