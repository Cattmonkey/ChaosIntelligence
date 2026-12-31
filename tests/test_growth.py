"""Exercise autonomous goal selection and reusable functions through Chaos itself."""

from copy import deepcopy
import json
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import Native, ResourceLimit
from chaos.modules import ProgramBundle


IMPORT = 'import "std/growth" as G; '
STEP = """
    fn examine(name) { exam(name) }
    await G.step(input.state,input.rows,examine,limit=input.limit)
"""
TRAIN = [(0, 0), (1, 0), (0, 1), (-2, 2), (2, 1)]
TEST = [(3, -2), (-2, -4)]
AUDIT = [(-3, 2), (0.5, -1), (2, 0.25)]


def energy(a, b):
    return a * a


def load(a, b):
    return energy(a, b) + b


def risk(a, b):
    return load(a, b) ** 2


def window(**signals):
    return [dict(x=[a, b], signals={k: fn(a, b) for k, fn in signals.items()}) for a, b in TRAIN]


def samples(fn):
    return [dict(x=[a, b], y=fn(a, b)) for a, b in TEST]


class GrowthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.create = ProgramBundle(IMPORT + 'G.create(input)')
        cls.planner = ProgramBundle(IMPORT + 'G.plan(input.state,input.rows)')
        cls.sync = ProgramBundle(IMPORT + STEP)
        cls.async_step = ProgramBundle(IMPORT + STEP.replace('fn examine', 'async fn examine'))
        cls.read = ProgramBundle(IMPORT + 'map(G.compile(input.state,input.name),input.points)')
        cls.initial = Evaluator().run(cls.create, {'input': 2})

    def plan(self, state, rows):
        return Evaluator().run(self.planner, {'input': dict(state=state, rows=rows)})

    def learn(self, state, rows, tests=None, *, limit=48, asynchronous=False):
        self.calls = []

        def examine(name):
            self.calls.append(name)
            return tests

        args = dict(state=state, rows=rows, limit=limit)
        before = deepcopy(args)
        e = Evaluator()
        program = self.async_step if asynchronous else self.sync
        try:
            r = e.run(program, dict(input=args, exam=Native('exam', examine, e)))
        finally:
            self.assertEqual(args, before)
        self.assertEqual(self.calls, [r['name']] if r['reason'] in ('accepted', 'holdout') else [])
        self.assertEqual(r['accepted'], r['reason'] == 'accepted')
        self.assertLessEqual(r['tried'], limit)
        if not r['accepted']:
            self.assertEqual(r['state']['nodes'], state['nodes'])
        return r

    def invalid(self, fn, *args, **kwargs):
        with self.assertRaises(LanguageError) as exc:
            fn(*args, **kwargs)
        self.assertNotIsInstance(exc.exception, ResourceLimit)

    def check_function(self, state, name, fn):
        args = dict(state=state, name=name, points=list(map(list, AUDIT)))
        self.assertEqual(Evaluator().run(self.read, {'input': args}), [fn(a, b) for a, b in AUDIT])

    def test_two_smaller_unlearnable_gaps_cannot_starve_the_third_goal(self):
        # Every available expression vanishes at zero. The two constant
        # channels therefore stay closer to zero but cannot be learned.
        state = Evaluator().run(self.create, {'input': 1})
        rows = [dict(x=[x], signals=dict(a=1, b=2, c=10 * x * x)) for x in range(3)]
        for name in ('a', 'b', 'c'):
            self.assertEqual(self.plan(state, rows)['name'], name)
            r = self.learn(state, rows, [dict(x=[3], y=90)])
            self.assertEqual((r['name'], r['accepted']), (name, name == 'c'))
            self.assertEqual(self.calls, ['c'] if name == 'c' else [])
            state = json.loads(json.dumps(r['state']))
        self.assertEqual([n['name'] for n in state['nodes']], ['c'])

    def test_assessment_rejects_noncanonical_history_even_on_a_new_input(self):
        initial = Evaluator().run(self.create, {'input': 1})
        rows = [dict(x=[x], signals=dict(c=x * x)) for x in range(3)]
        state = self.learn(initial, rows, [dict(x=[3], y=9)])['state']
        assess = ProgramBundle(IMPORT + 'G.assess(input,{name:"c",x:[4],y:16})')
        self.assertTrue(Evaluator().run(assess, {'input': state})['correct'])
        for token in ('[0.0]', '[-0]', '[ 0 ]', '[false]', '[0,0]', 'not JSON'):
            with self.subTest(token=token):
                invalid = deepcopy(state)
                seen = invalid['nodes'][0]['seen']
                seen[seen.index('[0]')] = token
                self.invalid(Evaluator().run, assess, {'input': invalid})

    def test_nonlinear_chain_can_be_reloaded_and_compiled_after_each_lesson(self):
        state = self.initial
        for name, fn, parents in [
            ('energy', energy, []),
            ('load', load, ['energy']),
            ('risk', risk, ['load']),
        ]:
            rows = window(**{name: fn})
            if parents:
                cold = self.learn(self.initial, rows, samples(fn))
                self.assertFalse(cold['accepted'])
            r = self.learn(state, rows, samples(fn), asynchronous=True)
            self.assertEqual((r['reason'], r['name'], r['parents']), ('accepted', name, parents))
            state = json.loads(json.dumps(r['state'], allow_nan=False))
            node = state['nodes'][-1]
            self.assertEqual((node['name'], node['parents']), (name, parents))
        for name, fn in [('energy', energy), ('load', load), ('risk', risk)]:
            self.check_function(state, name, fn)

    def test_two_nonlinear_parents_contribute_to_one_new_function(self):
        # Neither raw axis, nor any quadratic readout of raw axes, yields
        # the degree-four target. Both previously learned squares are needed.
        def vertical(x, y):
            return y * y

        def combined(x, y):
            return x**4 + y**4

        state = self.initial
        for name, fn in [('left', energy), ('right', vertical)]:
            r = self.learn(state, window(**{name: fn}), samples(fn))
            self.assertTrue(r['accepted'])
            state = r['state']
        r = self.learn(state, window(total=combined), samples(combined))
        self.assertEqual(r['reason'], 'accepted')
        self.assertCountEqual(r['parents'], ['left', 'right'])
        self.check_function(r['state'], 'total', combined)

    def test_hidden_square_goal_is_accepted_only_with_the_final_function(self):
        def quartic(x, y):
            return x**4

        # The only available channel measures x^4. No labels for x^2 are
        # present during training or when the examiner is called.
        rows = window(output=quartic)
        rows.append(dict(x=[-3, 1], signals={'output': 81}))
        r = self.learn(self.initial, rows, samples(quartic))
        self.assertEqual((r['reason'], r['operation'], r['parents']), ('accepted', 'construct', []))
        self.assertEqual(r['subgoals'], [[0, 'square']])
        self.assertEqual([n['name'] for n in r['state']['nodes']], ['output'])
        self.check_function(r['state'], 'output', quartic)

        limited = self.learn(self.initial, rows, limit=r['tried'] - 1)
        self.assertEqual((limited['reason'], limited['tried']), ('budget', r['tried'] - 1))
        bad = self.learn(self.initial, rows, [dict(x=[4, 5], y=0)])
        self.assertEqual((bad['reason'], bad['subgoals']), ('holdout', r['subgoals']))
        self.assertEqual(bad['state']['nodes'], [])

    def test_signed_projection_without_prior_functions_or_special_signal_names(self):
        name = '计量器"); throw "not code'

        def signal(x, y):
            return -2 * (x + y) ** 2

        r = self.learn(self.initial, window(**{name: signal}), samples(signal))
        self.assertEqual((r['reason'], r['operation'], r['parents']), ('accepted', 'construct', []))
        self.assertEqual(r['subgoals'], [[0, 1, 1]])
        self.check_function(r['state'], name, signal)

    def test_choice_uses_distance_to_a_whole_learned_function(self):
        state = self.learn(self.initial, window(energy=energy), samples(energy))['state']

        def near(x, y):
            return x * x + 0.5 * y

        rows = window(a=lambda x, y: y, energy=energy, z=near)
        # Compared with zero, a is closer. Compared with energy, z is closer.
        for tied in (window(z=energy, a=energy), window(a=energy, z=energy)):
            self.assertEqual(self.plan(self.initial, tied)['name'], 'a')
        self.assertEqual(self.plan(self.initial, window(a=lambda x, y: y, z=near))['name'], 'a')
        self.assertEqual(self.plan(state, rows)['name'], 'z')
        r = self.learn(state, rows, samples(near))
        self.assertEqual((r['name'], r['reason'], r['parents']), ('z', 'accepted', ['energy']))

    def test_holdout_veto_defers_failed_goal_without_damaging_old_function(self):
        state = self.learn(self.initial, window(energy=energy), samples(energy))['state']

        def other(x, y):
            return 2 * y

        rows = window(z=other, a=load)
        good = self.learn(state, rows, samples(load))
        bad = self.learn(state, rows, [dict(x=[3, -2], y=-100)])
        self.assertEqual((good['name'], good['reason'], bad['reason']), ('a', 'accepted', 'holdout'))
        for key in ('name', 'operation', 'tried', 'parents'):
            self.assertEqual(good[key], bad[key])
        self.check_function(bad['state'], 'energy', energy)
        self.assertEqual(self.plan(bad['state'], rows)['name'], 'z')
        self.assertEqual(self.learn(bad['state'], rows, samples(other))['reason'], 'accepted')

    def test_no_exam_for_quiet_known_or_drifting_signals_and_exhausted_budget(self):
        rows = window(energy=energy)
        short = self.learn(self.initial, rows, limit=1)
        self.assertEqual((short['reason'], short['tried']), ('budget', 1))
        state = self.learn(self.initial, rows, samples(energy))['state']
        self.assertEqual(self.learn(state, rows)['reason'], 'mastered')
        drift = window(energy=lambda a, b: a * a + 1, new=load)
        self.assertEqual(self.learn(state, drift)['reason'], 'drift')
        self.assertEqual(self.learn(self.initial, window(z=lambda a, b: 0))['reason'], 'quiet')

    def test_holdout_must_be_numeric_disjoint_and_nonempty(self):
        checks = samples(energy)
        for tests in (
            [],
            checks[:1] * 2,
            [dict(x=[1.0, -0.0], y=1)],
            [dict(x=[3], y=9)],
            [dict(x=[3, 0], y=True)],
            [dict(x=[i, 4], y=i * i) for i in range(7)],
        ):
            with self.subTest(tests=tests):
                self.invalid(self.learn, self.initial, window(a=energy), tests)
                self.assertEqual(self.calls, ['a'])

    def test_malformed_rows_state_and_budget_are_rejected_before_examination(self):
        for width in (0, 5, True, 2.0):
            self.invalid(Evaluator().run, self.create, {'input': width})
        rows = window(a=energy)
        for last in (
            dict(x=[1.0, -0.0]),
            dict(x=[2]),
            dict(x=[True, 1]),
            dict(signals={}),
            dict(signals={'a': True}),
            dict(signals={'a': 2**53}),
            dict(signals={'b': 1}),
            dict(extra=True),
        ):
            self.invalid(self.learn, self.initial, rows[:-1] + [dict(rows[-1], **last)])
            self.assertEqual(self.calls, [])
        for seq in (rows[:2], rows + [dict(x=[a, b], signals={'a': a * a}) for a, b in TEST]):
            self.invalid(self.learn, self.initial, seq)
            self.assertEqual(self.calls, [])
        for limit in (0, 65, True):
            self.invalid(self.learn, self.initial, rows, limit=limit)
            self.assertEqual(self.calls, [])
        s = self.learn(self.initial, rows, samples(energy))['state']
        for patch in (
            dict(schema=2),
            dict(extra=0),
            dict(nodes=s['nodes'] * 2),
            dict(nodes=[dict(s['nodes'][0], parents=['a'])]),
            dict(nodes=[dict(s['nodes'][0], sources=[['a']], parents=['a'])]),
            dict(nodes=[dict(s['nodes'][0], sources=[[2]])]),
            dict(nodes=[dict(s['nodes'][0], sources=[[0, 'unknown']])]),
            dict(nodes=[dict(s['nodes'][0], sources=[[0, 0, 1]])]),
            dict(nodes=[dict(s['nodes'][0], sources=[[0, 1, True]])]),
        ):
            self.invalid(self.learn, dict(s, **patch), window(b=load))
            self.assertEqual(self.calls, [])
