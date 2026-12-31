"""Follow normal, delayed and contended events through the actual runtime."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import (
    Evaluator,
    Final,
    Framework,
    LanguageError,
    ProviderSpec,
    Registry,
    Settings,
    compile_executable,
)
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_growth import IMPORT, energy, load, window, samples
from tests.test_plasticity_runtime import CAPS
from tests.test_process_integration import definition, wait_for


DEMO = example_path('growth').read_text(encoding='utf-8')
POINTS = [[0, 0], [1, 0], [0, 1], [-2, -2]]


class GrowthRuntimeTests(unittest.TestCase):
    def test_wide_window_returns_search_budget_before_default_vm_limit(self):
        state = Evaluator().run(IMPORT + 'G.create(4)')
        # Four verified projections with separate evidence, six residual channels.
        state.update(
            turn=4,
            nodes=[
                dict(
                    name=f'f{axis}', born=axis + 1, parents=[], sources=[[axis]], weights=[1],
                    activation='linear', hits=0, uses=0, transfers=0, recent=[],
                    seen=[f'[0,0,0,{i}]' for i in range(4)],
                )
                for axis in range(4)
            ],
        )
        rows = [
            dict(x=list(range(i, i + 4)), signals={f's{j}': 5 * i * i + 2 * i + 2 + j for j in range(6)})
            for i in range(6)
        ]
        result = Evaluator().run(
            IMPORT + 'fn check(n) { throw "unexpected exam" } await G.step(input.state,input.rows,check)',
            {'input': dict(state=state, rows=rows)},
        )
        self.assertEqual((result['reason'], result['tried']), ('budget', 32))

    def test_editor_source_graph_and_compiled_bot(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        params = analyze(IMPORT + 'G.step(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params], ['state', 'rows', 'examine', 'limit', 'replace'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=DEMO, capabilities=[])
            for mode, reason in [(None, 'accepted'), ('reject', 'holdout'), ('decline', 'declined')]:
                h = app.start_executable('p', 1, image, mode)
                r = h.result(45)
                self.assertEqual(r['reason'], reason)
                self.assertEqual((r['prediction'], r['size']), (169, 3) if mode is None else (None, 2))
                self.assertEqual(sum(e['type'] == 'bot.result.committed' for e in h.watch()), 1)
                for backend in ('source', 'graph'):
                    self.assertEqual(app.start('p', 1, mode, mode=backend).result(45), r)

    def test_process_reopens_and_agents_only_receive_live_requests(self):
        reads, exams = [], []

        def measure(request, context):
            x, y = request.input
            reads.append((x, y))
            return Final(dict(left=x * x, right=y * y))

        def check(request, context):
            goal = request.input
            exams.append(goal)
            if isinstance(goal, dict):
                return Final([dict(x=[-3, 4], y=625)])
            return Final([dict(x=[2, -1], y=4 if goal == 'left' else 1)])

        registry = Registry()
        registry.register_provider(ProviderSpec('local.sense', measure))
        registry.register_provider(ProviderSpec('local.exam', check))
        source = (
            IMPORT
            + '''
            agent observe { provider:"local.sense", tools:[] }
            agent examine { provider:"local.exam", tools:[] }
            let step = G.controller(observe,examine);
            export {step};
        '''
        )
        with tempfile.TemporaryDirectory() as tmp:

            def connect():
                return Framework(
                    str(Path(tmp) / 'growth.db'), settings=Settings(':memory:'), registry=registry
                )

            def send(n, event):
                app.send_process('p', 'dot', event, message_id=str(n))
                return wait_for(app, predicate=lambda p: p['turn'] == n, timeout=30)

            with connect() as app:
                app.create_project(
                    'p',
                    source='throw "bootstrap"',
                    files={'dot.chaos': source},
                    capabilities=['process.manage'],
                )
                app.create_process('p', 1, 'dot', definition(), state=Evaluator().run(IMPORT + 'G.create(2)'))
                self.assertEqual(wait_for(app, timeout=25)['output']['reason'], 'waiting')
                self.assertFalse(reads)
                for i, name in enumerate(('left', 'right'), 2):
                    self.assertEqual(send(i, {'learn': POINTS})['output']['name'], name)
            with connect() as app:
                goal = send(4, {'explore': [[1, 2], [2, 0], [1, 1]]})['output']
                self.assertEqual(goal['reason'], 'accepted')
                event = {'assess': dict(name=goal['name'], born=goal['born'], x=[2, 3], y=169)}
                after = send(5, event)
                self.assertEqual(after['output']['credited'], ['left', 'right', goal['name']])
                self.assertEqual(after['state']['events'], 1)
                self.assertNotIn('state', after['output'])
            self.assertEqual(len(reads), 8)
            self.assertEqual(exams, ['left', 'right', goal['goal']])

    def test_conflict_never_retries_or_adopts_losing_proposal(self):
        source = (
            IMPORT
            + '''
            fn read(p) { if input { throw "read on stale version" } else { {left:p[0]*p[0]} } }
            fn check(name) { [{x:[3,0],y:9}] }
            await G.revise("meter",0,{learn:[[0,0],[1,0],[-2,1]]},read,check,initial=G.create(2))
        '''
        )
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=source, capabilities=CAPS)
            store = app._store
            winner = Evaluator().run(IMPORT + 'G.create(3)')
            exchange = store.memory_compare_exchange

            def race(project, key, revision, data):
                self.assertEqual(data['nodes'][0]['name'], 'left')
                store.memory_put(project, key, winner)
                return exchange(project, key, revision, data)

            with patch.object(store, 'memory_compare_exchange', side_effect=race) as save:
                for stale in (False, True):
                    self.assertEqual(
                        app.start('p', 1, stale, mode='source').result(45),
                        dict(status='conflict', revision=1),
                    )
                save.assert_called_once()
            self.assertEqual(store.memory_get('p', 'meter'), winner)


class GrowthFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.learn = ProgramBundle(
            IMPORT
            + '''
            fn test(name) { input.tests }
            await G.step(input.state,input.rows,test,replace=input.replace)
        '''
        )
        cls.feedback = ProgramBundle(IMPORT + 'G.assess(input.state,input.sample)')
        cls.metrics = ProgramBundle(IMPORT + 'G.value(input)')
        cls.initial = Evaluator().run(IMPORT + 'G.create(2)')
        cls.a = cls.lesson(cls.initial, 'a', energy)['state']
        cls.b = cls.lesson(cls.a, 'b', load)['state']

    @classmethod
    def lesson(cls, s, name, fn, replace=False, veto=False):
        args = dict(state=s, rows=window(**{name: fn}), tests=samples(fn), replace=replace)
        if veto:
            args['tests'][0]['y'] += 1
        return Evaluator().run(cls.learn, {'input': args})

    def score(self, s, name, x, y, **fields):
        args = dict(state=s, sample=dict(name=name, x=x, y=y, **fields))
        return Evaluator().run(self.feedback, {'input': args})

    def reject(self, fn, *args, **kwargs):
        with self.assertRaises(LanguageError) as error:
            fn(*args, **kwargs)
        self.assertNotIsInstance(error.exception, ResourceLimit)

    def test_forty_late_outcomes_keep_bounded_history_and_preserve_split(self):
        s = self.b
        for i in range(40):
            hit = i % 5 != 0
            r = self.score(s, 'b', [i + 4, 1], (i + 4) ** 2 + int(hit), born=2)
            self.assertEqual((r['correct'], r['credited']), (hit, ['a', 'b'] if hit else []))
            s = r['state']
        stats = Evaluator().run(self.metrics, {'input': s})
        self.assertEqual(stats['b'], dict(uses=40, hits=32, transfers=0, score=24, recent=[True] * 4))
        self.assertEqual(stats['a'], dict(uses=0, hits=0, transfers=32, score=32, recent=[]))
        self.assertEqual(len(s['nodes'][1]['seen']), 5 + 2 + 8)
        for point in [[43.0, 1], [1.0, -0.0], [3, -2]]:
            self.reject(self.score, s, 'b', point, 0)
        self.reject(self.score, s, 'b', [44, 1], 0, born=1)
        self.reject(self.score, s, 'a', [44, 1], 0, born=True)

    def test_diamond_credits_shared_parent_exactly_once(self):
        def other(x, y):
            return x * x - y

        c = self.lesson(self.b, 'c', other)['state']
        d = self.lesson(c, 'd', lambda x, y: load(x, y) ** 2 + other(x, y) ** 2)
        self.assertCountEqual(d['parents'], ['b', 'c'])
        scored = self.score(d['state'], 'd', [4, 5], 21**2 + 11**2)
        self.assertEqual(scored['credited'], ['a', 'b', 'c', 'd'])
        self.assertEqual([n['transfers'] for n in scored['state']['nodes']], [1, 1, 1, 0])

    def test_only_verified_replacement_can_retire_an_unprotected_weak_leaf(self):
        s = dict(self.b, capacity=2)
        for i in range(4, 7):
            s = self.score(s, 'a', [i, 1], 0)['state']

        def target(x, y):
            return y * y

        self.assertEqual(self.lesson(s, 'y', target, True)['reason'], 'capacity')
        for i in range(4, 7):
            s = self.score(s, 'b', [i, 1], 0)['state']
        self.assertEqual(self.lesson(s, 'y', target)['reason'], 'capacity')
        veto = self.lesson(s, 'y', target, True, True)
        self.assertEqual(
            (veto['state']['nodes'], veto['reason'], veto['retired']), (s['nodes'], 'holdout', None)
        )
        r = self.lesson(s, 'y', target, True)
        self.assertEqual((r['retired'], r['reason']), ('b', 'accepted'))
        self.assertEqual([n['name'] for n in r['state']['nodes']], ['a', 'y'])
        self.assertEqual(s['nodes'][-1]['name'], 'b')

    def test_bad_history_or_stale_process_measurement_never_invokes_observer(self):
        for invalid in [dict(seen=[]), dict(seen=['x'] * 7), dict(hits=1), dict(born=2), dict(recent=[1])]:
            s = dict(self.a, nodes=[dict(self.a['nodes'][0], **invalid)])
            self.reject(Evaluator().run, self.metrics, {'input': s})
        source = (
            IMPORT
            + '''
            fn fail(x) { throw "callback invoked" }
            let run = G.controller(fail,fail);
            await run(input)
        '''
        )
        for fields in [{}, dict(born=2)]:
            sample = dict(name='a', x=[3, 4], y=9, **fields)
            self.reject(Evaluator().run, source, {'input': dict(state=self.a, input=dict(assess=sample))})

    def test_full_graph_proposal_adopts_only_after_review_and_preserves_parents(self):
        s = self.lesson(self.b, 'c', lambda x, y: y * y)['state']
        s = dict(s, capacity=3)
        for i in range(4, 7):
            s = self.score(s, 'c', [i, 1], 0)['state']
        src = ProgramBundle(
            IMPORT
            + '''
            let probes = [[0,0],[1,1],[2,2]];
            fn check(goal) { input.tests }
            let preview = G.propose(input.state,probes,replace=input.replace);
            let r = await G.explore(input.state,probes,check,replace=input.replace);
            [preview,r]
        '''
        )

        def run(replace, tests):
            return Evaluator().run(src, {'input': dict(state=s, replace=replace, tests=tests)})

        self.assertEqual(run(False, [])[1]['reason'], 'capacity')
        for tests, reason in [
            ([], 'declined'),
            ([dict(x=[2, 1], y=80)], 'holdout'),
            ([dict(x=[2, 1], y=81)], 'accepted'),
        ]:
            goal, r = run(True, tests)
            self.assertEqual((r['reason'], r['goal']), (reason, goal))
            self.assertEqual((goal['replace'], goal['parents']), ('c', ['a', 'b']))
            if reason == 'accepted':
                self.assertEqual(r['retired'], 'c')
                self.assertEqual(r['state']['nodes'][:2], s['nodes'][:2])
            else:
                self.assertIsNone(r['retired'])
                self.assertEqual(s['nodes'], r['state']['nodes'])
