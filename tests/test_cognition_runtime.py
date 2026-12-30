"""A learned function remains usable as a native Bot planner and as a dispatcher."""
from pathlib import Path
import unittest

from chaos import Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, Settings
from chaos import compile_executable
from chaos.capture_frames import Edge
from chaos.capture_graph import seal
from chaos.generic_functions import NextDescriptor
from chaos.ide_language import analyze, format_source
from chaos.language import Function, Native, ResourceLimit
from tests._capture_reference187 import no_seed_seal
from tests.test_cognition_structure import BASE, EVOLVE, REVIEW, TRAIN
from examples.feedback.cognition_study import EPISODE, instrument


DEMO = (Path(__file__).resolve().parents[1]/'examples/feedback/cognition.chaos').read_text(encoding='utf-8')
IMPORT = 'import "std/cognition" as C; '


class RuntimeTests(unittest.TestCase):
    def test_ide_executable_and_bot_give_the_same_verified_evidence(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        params = analyze(IMPORT+'C.run(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params], ['state','signals','task','library','pool','observe','budget'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p',source=DEMO,capabilities=[])
            for name, generation, route, outcome, count in (
                    (None,1,'observe','passed',1), ('shift',1,'inherit','rejected',0),
                    ('recover',2,'fresh','passed',0), ('offline',1,'observe','abstained',0)):
                with self.subTest(name=name):
                    h = app.start_executable('p',1,image,name)
                    r = h.result(45)
                    d = r['decision']
                    self.assertEqual((r['generation'], d['route'], d['outcome'], d['queries']),
                                     (generation,route,outcome,count))
                    self.assertEqual(r['bot'], 'achieved' if outcome=='passed' else 'exhausted')
                    self.assertEqual(r['predictionAtMinus5'], -2004 if outcome=='passed' else None)
                    events = [e['type'] for e in h.watch()]
                    self.assertEqual(events.count('bot.result.committed'),1)
                    self.assertEqual(events.count('program.probe.completed'),int(outcome!='abstained'))
                    self.assertEqual(app.start('p',1,name,mode='source').result(45),r)
            self.assertEqual(app.start('p',1,None,mode='graph').result(45)['predictionAtMinus5'],-2004)

    def test_cli_replays_real_training_and_review_scores(self):
        # Compute each compact scorecard from its original readings. Replay the
        # same literal rows as the single-command demo without calling the Bot.
        import re
        records = re.findall(r'row\((\d+),(true|false),(-?10),(-?10)\)', DEMO)
        self.assertEqual(len(set(n for n,*_ in records)),10)
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('e',source=EPISODE,capabilities=[])
            app.create_project('demo',source=DEMO,capabilities=[])
            for n, replaced, fresh, inherited in records:
                layout = (replaced=='true', int(n) in (13,16), int(n) in (4,8,12,18,21))
                case, _ = instrument(int(n),layout)
                row = app.start('e',1,case,mode='source').result(45)
                self.assertEqual(row['scores'],dict(fresh=int(fresh),inherit=int(inherited),observe=9,abstain=0))
                if n=='1':
                    self.assertEqual(row,app.start('demo',1,'episode',mode='source').result(45))

    def test_higher_order_binding_routes_once_and_never_calls_on_abstention(self):
        source = IMPORT + '''
            var log = [];
            fn fresh(v) { log=append(log,"fresh");v+1 }
            async fn old(v) { log=append(log,"inherit");await sleep(0);v*2 }
            agent reader { provider:"fixture",tools:[] }
            let send = C.bind(C.create(input),{inherit:old,fresh:fresh,observe:reader});
            let job = send({field:true},21);
            let before = log;
            let r = await job;
            [before,log,r.invoked,r.output]
        '''
        calls = []
        def observe(req,context):
            calls.append(req.input)
            return Final(63)
        registry = Registry()
        registry.register_provider(ProviderSpec('fixture',observe))
        with Framework(settings=Settings(':memory:'),registry=registry) as app:
            app.create_project('p',source=source,capabilities=[])
            for route, log, answer in [('fresh',['fresh'],22),('inherit',['inherit'],42),
                                       ('abstain',[],None),('observe',[],63)]:
                self.assertEqual(app.start('p',1,route,mode='source').result(45),
                                 [[],log,route!='abstain',answer])
        self.assertEqual(calls,[21])
        with self.assertRaises(LanguageError):
            Framework.evaluate(IMPORT+'C.bind(C.create(),{inherit:1,fresh:abs,observe:abs})')
        with self.assertRaises(LanguageError):
            Framework.evaluate(IMPORT+'''
                fn leak(x) { abs }
                await C.bind(C.create(),{inherit:abs,fresh:leak,observe:abs})({flag:false},0)
            ''')

    def test_generation_limit_keeps_the_last_admitted_tree_callable(self):
        top = 2**53-1
        first = Framework.evaluate(EVOLVE, {'input':dict(state=dict(BASE,generation=top-1),
                                                          training=TRAIN,review=REVIEW)})
        self.assertEqual(first['state']['generation'], top)
        self.assertEqual(Framework.evaluate(IMPORT+'C.plan(input,{local:true}).route',
                                            {'input':first['state']}),'inherit')
        with self.assertRaises(LanguageError):
            Framework.evaluate(EVOLVE, {'input':dict(state=dict(BASE,generation=top),
                                                      training=TRAIN,review=REVIEW)})


class BotResourceTests(unittest.TestCase):
    def test_completed_adapters_close_under_live_decision_even_when_close_creates_more(self):
        base = '''
        var log=[];
        class Child {
          fn __next__(self) { {done:true,value:null} }
          fn __close__(self) { for x in [1,2] { log=append(log,x) };null }
        }
        '''
        end = '''
        fn verify(s) { {done:true,context:null,output:log} }
        let b=bot("drain",fn(s){1},execute,verify);
        let r=await b();[r.status,r.output,log]
        '''
        for middle in (
            '''class Parent {
                 fn __next__(self) { {done:true,value:null} }
                 fn __close__(self) { next(Child());null }
               }
               fn execute(p,s) { next(Parent());1 }''',
            '''class Parent {
                 async fn __anext__(self) { {done:true,value:null} }
                 async fn __aclose__(self) { await sleep(0);next(Child());null }
               }
               async fn execute(p,s) { await anext(Parent());1 }''',
            '''fn* stream(){try{yield 0}finally{next(Child());null}}
               fn execute(p,s) { next(stream());1 }''',
            '''fn execute(p,s) { let c=Child();next(c);close(c);1 }''',
            '''class Broken {
                 fn __next__(self) { {done:true,value:null} }
                 fn __close__(self) { throw "bad" }
               }
               fn execute(p,s) { next(Broken());next(Child());1 }'''):
            with self.subTest(middle=middle), Framework(settings=Settings(':memory:')) as app:
                app.create_project('p',source=base+middle+end,capabilities=[])
                actual = app.start('p',1,None,mode='source').result(45)
                self.assertEqual(actual,['needs_reconciliation',None,[1,2]] if 'Broken' in middle
                                 else ['achieved',[1,2],[1,2]])

    def test_shared_prelude_preserves_charge_and_does_not_hide_authority(self):
        ev = Evaluator(step_limit=100000)
        snapshots = [ev.env.snapshot(),ev.env.snapshot()]
        for n in range(64):
            roots = snapshots + [None]*n
            before = ev.steps
            no_seed_seal(ev,roots,None)
            old = ev.steps-before
            before = ev.steps
            seal(ev,roots,None)
            self.assertEqual(ev.steps-before,old)
        capsule = NextDescriptor(ev,None)
        token = Native('next',lambda:None,ev,generic=capsule)
        ev.env.bind('adapter',Native('adapter',lambda:None,ev,captures=(token,)))
        scope = ev.env.snapshot()
        chain = []
        for i in range(90):
            fn = Function([],None,(),scope.snapshot(),str(i),ev)
            scope.bind(str(i),fn)
            chain.append(fn)
        roots = [Edge(ev,frozenset({'read'}),(chain[-1],)),
                 Edge(ev,frozenset({'read','write'}),(chain[-1],))]
        seal(ev,roots,None)
        self.assertEqual(capsule.capabilities,frozenset({'read'}))
        chain[0].env.values['tool']=Native('tool',lambda:None,Evaluator())
        with self.assertRaises(LanguageError) as error:
            seal(ev,roots,None)
        self.assertEqual(error.exception.code,'ownership_error')
        with self.assertRaises(ResourceLimit):
            seal(ev,[[0]*10000,[0]*10000],None)
