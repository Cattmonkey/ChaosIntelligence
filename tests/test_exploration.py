"""Active experiments select integer inputs without consulting the hidden sensor."""
from collections import Counter
from itertools import combinations
import unittest

from chaos import (Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry,
                   Settings, compile_executable, load_executable)
from chaos.ide_language import analyze, format_source
from chaos.language import Native
from chaos.modules import ProgramBundle


SOURCE = '''
import "std/induction" as I;
fn observe(x) { tool("sensor.read",x) }
await I.explore(input.candidates,input.known,input.pool,observe,budget=input.budget)
'''
KNOWN = [dict(input=x, expect=x) for x in (1, 2)]
RECIPES = {'line': [['add', 0]], 'magnitude': [['abs']], 'low': [['upper', 3]],
           'high': [['upper', 6]], 'both': [['abs'], ['upper', 4]]}


def request(**options):
    return dict({'known': KNOWN, 'candidates': RECIPES, 'pool': [10, 0, 5, -2, 7], 'budget': 2}, **options)


def score(x):
    # A separate numerical oracle with no access to the language compiler.
    counts = Counter([x, abs(x), min(x, 3), min(x, 6), min(abs(x), 4)]).values()
    return max(counts), sum(n*n for n in counts), x


class ExplorationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = ProgramBundle(SOURCE)

    def setUp(self):
        self.calls = []

    def query(self, sensor=abs, **options):
        def observe(name, x):
            self.assertEqual(name, 'sensor.read')
            self.calls.append(x)
            return sensor(x)

        return Evaluator(tool_handler=observe).run(self.bundle, {'input': request(**options)})

    def test_minimax_then_sum_of_squares_then_numeric_order_in_every_pair(self):
        # -2 splits 3:2, 5 splits 3:1:1, 10 and 7 split 2:1:1:1, 0 does not split.
        for a, b in combinations(request()['pool'], 2):
            with self.subTest(a=a, b=b):
                worst, squares, point = min(score(a), score(b))
                plan = self.query(pool=[a, b], budget=0)
                self.assertEqual(plan['status'], 'exhausted')
                self.assertEqual(plan['next'], dict(worst=worst, squares=squares, input=point))
                self.assertIsNone(plan['steps'])
                self.assertEqual(plan['history'], [])
        self.assertEqual(self.calls, [])

    def test_recompute_only_for_survivors_and_never_spend_an_extra_reading(self):
        plan = self.query(budget=1)
        self.assertEqual(plan['status'], 'exhausted')
        self.assertEqual(plan['initial'], sorted(RECIPES))
        self.assertEqual(plan['remaining'], ['line', 'magnitude'])
        self.assertEqual(plan['history'], [dict(input=7, actual=7, before=5, after=2, worst=2, squares=7)])
        self.assertEqual(plan['next'], dict(input=-2, worst=1, squares=2))
        self.assertEqual(self.calls, [7])

        self.calls.clear()
        plan = self.query(sensor=lambda x: min(x, 3))
        self.assertEqual(self.calls, [7])
        self.assertEqual(plan['remaining'], ['low'])
        self.assertEqual(plan['steps'], RECIPES['low'])
        self.assertIsNone(plan['next'])

    def test_aliases_vote_once_but_equivalence_on_a_finite_pool_is_not_identity(self):
        repeated = dict(RECIPES, z=RECIPES['line'], other=RECIPES['line'])
        with_aliases = self.query(candidates=repeated, budget=0)
        self.assertEqual(with_aliases['aliases'], {'z': 'line', 'other': 'line'})
        self.assertEqual(with_aliases['next'], dict(input=7, worst=2, squares=7))
        for pool in ([], [0, 3]):
            result = self.query(candidates={'a': [['add', 0]], 'b': [['mul', 1]]}, pool=pool)
            self.assertEqual(result['status'], 'ambiguous')
            self.assertEqual(result['remaining'], ['a', 'b'])
            self.assertIsNone(result['next'])
            self.assertIsNone(result['steps'])
        self.assertEqual(self.calls, [])

    def test_contradiction_is_not_a_fallback_choice(self):
        bad = self.query(known=[KNOWN[0], dict(input=2, expect=-1)])
        self.assertEqual((bad['status'], bad['history']), ('contradiction', []))
        self.assertEqual(self.calls, [])
        result = self.query(sensor=lambda x: -100)
        self.assertEqual((result['status'], result['remaining']), ('contradiction', []))
        self.assertEqual(result['history'][0]['after'], 0)
        self.assertIsNone(result['steps'])
        self.assertIsNone(result['next'])
        self.assertEqual(self.calls, [7])

    def test_validation_before_effects_and_strict_readings(self):
        for invalid in [dict(pool=[-2, 1]), dict(pool=[7, 7]), dict(pool=[False]), dict(pool=[1000001]),
                        dict(pool=list(range(3, 16))), dict(budget=-1), dict(budget=9), dict(budget=True),
                        dict(known=KNOWN[:1]), dict(candidates={}), dict(candidates=dict(RECIPES, z=[['mul', True]]))]:
            with self.subTest(invalid=invalid), self.assertRaises(LanguageError):
                self.query(**invalid)
        self.assertEqual(self.calls, [])
        for answer in (True, 7.0, '7', 1000000001):
            self.calls.clear()
            with self.subTest(answer=answer), self.assertRaises(LanguageError):
                self.query(sensor=lambda x: answer)
            self.assertEqual(self.calls, [7])

    def test_cold_async_observer_compiled_and_interpreted(self):
        source = SOURCE.replace('fn observe', 'async fn observe')
        self.assertFalse(analyze(source)['diagnostics'])
        for code in (ProgramBundle(source), load_executable(compile_executable(format_source(source)))):
            calls = []
            ev = Evaluator(tool_handler=lambda name, x: calls.append(x) or abs(x))
            result = ev.run(code, {'input': request()})
            self.assertEqual(calls, [7, -2])
            self.assertEqual(result['status'], 'identified')
            self.assertEqual(result['steps'], RECIPES['magnitude'])
            self.assertEqual(result['history'][1], dict(input=-2, actual=2, before=2, after=1, worst=1, squares=2))
            self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_nested_cold_observation_is_rejected_without_chasing_its_effect(self):
        source = SOURCE.replace('fn observe(x) { tool("sensor.read",x) }', """
            async fn effect(x) { tool("sensor.read",x) }
            async fn observe(x) { effect(x) }
        """)
        ev = Evaluator(tool_handler=lambda name, x: self.calls.append(x) or x)
        with self.assertRaises(LanguageError):
            ev.run(source, {'input': request()})
        self.assertEqual(self.calls, [])
        self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_registered_agent_sees_only_chosen_integers(self):
        registry = Registry()
        registry.register_provider(ProviderSpec('fixture.observe',
            lambda req, ctx: self.calls.append(req.input) or Final(abs(req.input))))
        source = '''
            import "std/induction" as I;
            agent reader { provider:"fixture.observe",tools:[] }
            let cold = I.explore(input.candidates,input.known,input.pool,reader);
            let selected = await I.explore(input.candidates,input.known,input.pool,reader);
            map(I.compile(selected.steps),[-20,-1,8])
        '''
        with Framework(settings=Settings(':memory:'), registry=registry) as app:
            app.create_project('study', source=source, capabilities=[])
            self.assertEqual(app.start('study', 1, request(), mode='source').result(20), [20, 1, 8])
        self.assertEqual(self.calls, [7, -2])

    def test_observer_cannot_replace_the_program_under_evaluation(self):
        ev = Evaluator()

        def mutate(options):
            options['line'][0][1] = 99

        result = ev.run('''
            import "std/induction" as I;
            let options={line:[["add",0]],mag:[["abs"]]};
            fn observe(x) { mutate(options); x }
            await I.explore(options,input,[-1],observe)
        ''', {'input': KNOWN, 'mutate': Native('mutate', mutate, ev)})
        self.assertEqual(result['remaining'], ['line'])
        self.assertEqual(result['steps'], [['add', 0]])

    def test_seven_rounds_are_bounded_and_discard_uninformative_points(self):
        # Each candidate differs from the others at just one point. A result
        # of 1 rules out exactly one hypothesis every time.
        candidates = {str(x): [['add', -x], ['abs'], ['upper', 1]] for x in range(3, 11)}
        known = [dict(input=x, expect=1) for x in (1, 2)]
        plan = self.query(lambda x: 1, candidates=candidates, known=known,
                          pool=list(range(3, 15)), budget=7)
        self.assertEqual(self.calls, list(range(3, 10)))
        self.assertEqual(plan['remaining'], ['10'])
        for h in plan['history']:
            self.assertEqual(h['worst'], h['after'])
            self.assertEqual(h['squares'], 1 + h['after'] ** 2)
