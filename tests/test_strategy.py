"""Search feedback is functional. Admission to the program library is transactional."""
from pathlib import Path
import unittest
from unittest.mock import patch

from chaos import Framework, LanguageError, RunFailed, Settings, compile_executable
from chaos.ide_language import analyze, format_source
from chaos.runtime import Context


IMPORT = 'import "std/strategy" as S; '
DEMO = (Path(__file__).resolve().parents[1] / 'examples/feedback/strategy.chaos').read_text(encoding='utf-8')
CAPS = ['memory.read', 'memory.compare_exchange']
SOURCE = IMPORT + '''
import "std/induction" as I;
if input.op == "read" { await I.priors("book") }
else if input.op == "workers" { await I.learn("book",input.tasks,{},policy=S.create()) }
else if input.op == "fixed" { await I.learn("book",input.tasks) }
else { await I.learn("book",input.tasks,policy=input.policy) }
'''


def task(name, f, train=(1, 2, 3)):
    def rows(points):
        return [dict(input=x, expect=f(x)) for x in points]
    return dict(name=name, train=rows(train), holdout=rows((-3, 5)))


LINE = task('gain', lambda x: 3*x+1)
EXTENDED = task('distance', lambda x: abs(3*x+1), (-2, 1, 2))
BAD = task('ambiguous', lambda x: abs(3*x+1))


class StrategyTests(unittest.TestCase):
    def test_choice_and_feedback_can_be_branched_without_mutating_prior_turns(self):
        result = Framework.evaluate(IMPORT + '''
        let p = S.create(4);
        let a = S.begin(p,true);
        let b = S.begin(a.finish(1,"passed"),true);
        let rejected = S.plan(b.finish(2,"rejected"),true);
        let costly = S.plan(b.finish(2,"passed"),true);
        let equal = S.plan(b.finish(1,"passed"),true);
        let exhausted = S.plan(S.begin(b.finish(1,"passed"),true).finish(2,"exhausted"),true);
        [p,a.plan,b.plan,rejected,costly,equal,exhausted,S.plan(a.finish(1,"passed"),false)]
        ''')
        self.assertEqual(result[0], dict(schema=1, turn=0, limit=4, history=[]))
        self.assertEqual([(r['mode'],r['budget'],r['reason']) for r in result[1:]], [
            ('inherit',4,'sample'), ('fresh',4,'sample'), ('inherit',2,'switch'),
            ('inherit',2,'cost'), ('fresh',2,'tie'), ('fresh',4,'expand'), ('fresh',4,'empty')])

    def test_invalid_observations_or_inconsistent_history_cannot_advance(self):
        for expr in ('S.create(0)', 'S.create(13)', 'S.create(true)',
                     'a.finish(1,"exhausted")', 'a.finish(0,"passed")', 'a.finish(5,"passed")',
                     'a.finish(1.0,"passed")', 'a.finish(1,"matched")',
                     'S.plan(set(p,"turn",2),true)', 'S.plan(set(p,"extra",1),true)',
                     'S.begin(set(p,"schema",true),true)', 'S.plan(set(p,"limit",0),true)',
                     'S.begin(set(p,"history",[set(row,"mode","all")]),true)',
                     'S.plan(set(p,"history",[set(row,"data",[])]),true)',
                     'S.plan(set(p,"history",[set(row,"tried",false)]),true)'):
            with self.subTest(expr=expr), self.assertRaises(LanguageError):
                Framework.evaluate(IMPORT + '''
                    let a = S.begin(S.create(),true);
                    let p = a.finish(1,"passed");
                    let row = p.history[0];
                ''' + expr)

    def test_window_forgets_old_success_and_samples_the_missing_route_again(self):
        result = Framework.evaluate(IMPORT + '''
        var p = S.begin(S.create(1),true).finish(1,"passed");
        for i in range(6) { p = S.begin(p,false).finish(1,"passed") };
        S.plan(p,true)
        ''')
        self.assertEqual((result['turn'],result['mode'],result['reason'],result['budget']),
                         (8,'inherit','sample',1))
        self.assertEqual((result['fresh']['passed'],result['inherit']['count']), (6,0))

    def test_full_history_and_many_compositions_fit_default_step_limit(self):
        source = 'import "std/induction" as I; await I.practice(input.state,input.task,input.library)'
        state = dict(schema=1,turn=6,limit=12,
                     history=[dict(mode='fresh',budget=12,tried=1,outcome='rejected')]*6)
        lib = {str(i): [['add',-101-i],['mul',2],['mul',3]] for i in range(8)}
        points = (-6,-2,-1,0,1,2,3,6)
        request = dict(state=state,library=lib,task=task('square',lambda x:x*x,points))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p',source=source,capabilities=[])
            result = app.start('p',1,request,mode='source').result(45)
        self.assertEqual(result['outcome'], 'exhausted')
        trace = result['search']['trace']
        self.assertEqual([t['origin'] for t in trace], ['library','compose']*6)
        for row in trace:
            x = points[0]
            for parent in row['parents']:
                x = 6*(x-101-int(parent))
            self.assertEqual(row['counterexample'],dict(input=-6,actual=x,expect=36))

    def test_formatted_compiled_cli_demo_runs_offline(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        params = analyze(IMPORT+'S.begin(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params], ['policy','available'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app, patch.object(
                Context,'model_agent',side_effect=AssertionError('No model expected')):
            app.create_project('p',source=DEMO,capabilities=CAPS)

            def run(value):
                return app.start_executable('p',1,image,value).result(45)

            self.assertEqual(run('status')['revision'], 0)
            rounds = [run(i) for i in range(4)]
            self.assertEqual([(r['mode'], r['budget'], r['outcome']) for r in rounds], [
                ('inherit',4,'rejected'), ('fresh',4,'passed'),
                ('fresh',2,'exhausted'), ('fresh',4,'passed')])
            self.assertEqual(rounds[-1]['steps'], [['mul',4],['add',1],['abs'],['upper',12]])
            self.assertEqual(run('status')['policy']['turn'], 4)
            self.assertEqual(run(3), dict(status='conflict',revision=4))


class StrategyLibraryTests(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('p',source=SOURCE,capabilities=CAPS)
        self.store = self.app._store
        self.initial = Framework.evaluate(IMPORT + 'S.create()')

    def execute(self, op, *tasks, policy=None):
        request = dict(op=op, tasks=list(tasks), policy=self.initial if policy is None else policy)
        return self.app.start('p',1,request,mode='source').result(45)

    def test_verified_prior_replays_without_samples_and_links_across_turns(self):
        self.assertEqual(self.execute('read'), dict(revision=0, library={}))
        result = self.execute('adaptive', LINE, EXTENDED)
        self.assertEqual((result['status'],result['policy']['turn']), ('stored',2))
        self.assertEqual([r['plan']['mode'] for r in result['tasks']], ['fresh','inherit'])
        self.assertEqual(result['tasks'][1]['parent'], 'gain')
        line = [['mul',3],['add',1]]
        self.assertEqual(self.execute('read'), dict(revision=1,library=dict(gain=line,distance=line+[['abs']])))
        book = self.store.memory_get('p','book')
        self.assertEqual(set(book), {'schema','entries'})
        book['entries'][0]['suffix'][0][1] = 4
        self.store.memory_put('p','book',book)
        with self.assertRaises(RunFailed):
            self.execute('read')

    def test_rejected_batch_returns_evidence_but_publishes_no_partial_functions(self):
        rejected = self.execute('adaptive', LINE, BAD)
        self.assertEqual((rejected['status'], rejected['revision']), ('rejected',0))
        self.assertEqual([r['outcome'] for r in rejected['policy']['history']], ['passed','rejected'])
        self.assertEqual(self.execute('read'), dict(revision=0, library={}))
        with self.assertRaises(RunFailed):
            self.execute('workers', LINE)
        saved = self.execute('fixed', LINE)
        self.assertNotIn('policy', saved)
        self.assertNotIn('plan', saved['tasks'][0])
        added = self.execute('adaptive', EXTENDED, policy=rejected['policy'])
        self.assertEqual(added['status'], 'stored')
        self.assertEqual(added['tasks'][0]['plan']['mode'], 'fresh')
        self.assertEqual(added['tasks'][0]['search']['parents'], [])
        self.assertEqual(added['tasks'][0]['parent'], 'gain')

    def test_racing_library_never_returns_an_advanced_policy(self):
        exchange = self.store.memory_compare_exchange

        def intervene(project_id,key,revision,value):
            self.store.memory_put(project_id,key,dict(schema=1,entries=[]))
            return exchange(project_id,key,revision,value)

        with patch.object(self.store,'memory_compare_exchange',side_effect=intervene):
            result = self.execute('adaptive', LINE)
        self.assertEqual((result['status'],result['revision']), ('conflict',1))
        self.assertNotIn('policy', result)
        self.assertEqual(self.execute('read'), dict(revision=1,library={}))
