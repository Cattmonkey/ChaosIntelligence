"""Infer a portable operator from observations and transfer it to unseen inputs."""

from copy import deepcopy
import json
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import Native, ResourceLimit
from chaos.modules import ProgramBundle


IMPORT = 'import "std/architecture" as A; '
STEP = """
    fn examine(name) { exam(name) }
    await A.step(input.state,input.job,examine)
"""
NAME = '感测"); throw "not code'
TRAIN = [(0, 0), (1, 0), (0, 1), (-2, 2), (2, 1), (-1, -2)]
EXAM = [(3, -2), (-2, -4)]
AUDIT = [(-3, 2), (0.5, -1), (2, 0.25), (-3, -4)]


def samples(fn, points=TRAIN):
    return [dict(x=list(p), y=fn(*p)) for p in points]


def job(fn, name=NAME, points=TRAIN):
    return dict(name=name, train=samples(fn, points))


def joint(x, y):
    return (x + y) ** 2


class ArchitectureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.create = ProgramBundle(IMPORT + 'A.create(input)')
        cls.sync = ProgramBundle(IMPORT + STEP)
        cls.async_step = ProgramBundle(IMPORT + STEP.replace('fn examine', 'async fn examine'))
        cls.bound = ProgramBundle(IMPORT + 'map(A.compile(input.state,input.key),input.points)')
        cls.unbound = ProgramBundle(IMPORT + 'map(A.operator(input.state,input.key),input.points)')
        cls.initial = Evaluator().run(cls.create, {'input': 2})

    def learn(self, state, task, tests, *, asynchronous=False):
        self.calls = []

        def examine(name):
            self.calls.append(name)
            return tests

        args = dict(state=state, job=task)
        before = deepcopy((args, tests))
        e = Evaluator()
        program = self.async_step if asynchronous else self.sync
        try:
            r = e.run(program, dict(input=args, exam=Native('exam', examine, e)))
        finally:
            self.assertEqual((args, tests), before)
        self.assertEqual(self.calls, [task['name']] if r['reason'] in ('accepted', 'holdout') else [])
        self.assertEqual(r['accepted'], r['reason'] == 'accepted')
        self.assertLessEqual(r['tried'], r['plan']['budget'])
        self.assertEqual(r['tried'], (r['candidates'] + 2) // 3)
        self.assertEqual(r['state']['policy']['turn'], r['state']['bank']['turn'])
        self.assertEqual(json.loads(json.dumps(r['state'], allow_nan=False)), r['state'])
        return r

    def invalid(self, fn, *args):
        with self.assertRaises(LanguageError) as exc:
            fn(*args)
        self.assertNotIsInstance(exc.exception, ResourceLimit)

    def predict(self, program, state, key, points=AUDIT):
        args = dict(state=state, key=key, points=list(map(list, points)))
        return Evaluator().run(program, {'input': args})

    def test_compiled_and_unbound_functions_survive_checkpoint_roundtrip(self):
        r = self.learn(self.initial, job(joint), samples(joint, EXAM), asynchronous=True)
        self.assertEqual((r['reason'], r['plan']['mode']), ('accepted', 'fresh'))
        self.assertIsInstance(r['operator'], str)
        state = json.loads(json.dumps(r['state']))
        expected = [joint(*p) for p in AUDIT]
        self.assertEqual(self.predict(self.bound, state, NAME), expected)
        self.assertEqual(self.predict(self.unbound, state, r['operator']), expected)
        self.invalid(self.predict, self.unbound, state, r['operator'], [(1,)])
        self.invalid(self.predict, self.unbound, state, r['operator'], [(1, True)])
        self.invalid(self.predict, self.bound, state, 'missing task')
        self.invalid(self.predict, self.unbound, state, 'missing operator')

    def test_operator_is_independent_of_binding_and_reused_for_new_axes(self):
        # Unit vectors identify the active coordinates. Mixed trials must
        # distinguish the joint square from a sum of individual squares.
        probes = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (2, 1, -1), (-1, 2, 1), (3, -2, 2)]
        checks = [(-3, 1, -2), (0, 2, -1)]
        audit = [(0.5, 2, 1), (-2, 3, -3)]
        initial = Evaluator().run(self.create, {'input': 3})

        def first(x, y, z):
            return joint(x, z)

        def second(x, y, z):
            return joint(y, z)

        a = self.learn(initial, job(first, 'first', probes), samples(first, checks))
        self.assertEqual((a['reason'], a['plan']['mode']), ('accepted', 'fresh'))
        b = self.learn(a['state'], job(second, 'second', probes), samples(second, checks))
        self.assertEqual((b['reason'], b['plan']['mode']), ('accepted', 'inherit'))
        self.assertEqual((b['operation'], b['operator']), ('rebind', a['operator']))
        state = json.loads(json.dumps(b['state']))
        for name, fn in [('first', first), ('second', second)]:
            self.assertEqual(self.predict(self.bound, state, name, audit), [fn(*p) for p in audit])
        self.assertEqual(self.predict(self.unbound, state, a['operator']), [joint(*p) for p in AUDIT])
        self.invalid(self.predict, self.unbound, state, a['operator'], audit)
        self.invalid(self.predict, self.bound, state, 'first', AUDIT)

    def test_inheritance_cost_or_rejection_changes_only_future_tasks(self):
        # Identical evidence up to the external examination. Only the next
        # task may observe a different search plan.
        first = self.learn(self.initial, job(joint, 'first'), samples(joint, EXAM))
        before = first['state']
        passed = self.learn(before, job(joint, 'second'), samples(joint, EXAM))
        rejected = self.learn(before, job(joint, 'second'), [dict(x=[3, -2], y=2)])
        self.assertEqual(passed['reason'], 'accepted')
        self.assertEqual(rejected['reason'], 'holdout')
        self.assertEqual((passed['plan'], passed['tried']), (rejected['plan'], rejected['tried']))
        self.assertEqual(passed['plan']['mode'], 'inherit')
        self.assertLess(passed['tried'], first['tried'])
        cheap = self.learn(passed['state'], job(joint, 'third'), samples(joint, EXAM))
        changed = self.learn(rejected['state'], job(joint, 'third'), samples(joint, EXAM))
        self.assertEqual((cheap['plan']['mode'], changed['plan']['mode']), ('inherit', 'fresh'))
        self.assertLess(cheap['plan']['budget'], passed['plan']['budget'])
        self.assertEqual(self.predict(self.bound, rejected['state'], 'first'), [joint(*p) for p in AUDIT])

    def test_numeric_weights_and_negative_projections_are_derived_from_samples(self):
        for fn in (lambda x, y: 2 * x - 3 * y, lambda x, y: -2 * (x - y) ** 2):
            with self.subTest(observations=samples(fn)):
                r = self.learn(self.initial, job(fn), samples(fn, EXAM))
                self.assertTrue(r['accepted'])
                self.assertEqual(self.predict(self.bound, r['state'], NAME), [fn(*p) for p in AUDIT])

    def test_asymmetric_operator_keeps_its_port_order_when_rebound(self):
        def left(x, y):
            return 2 * x - 3 * y

        def right(x, y):
            return left(y, x)

        a = self.learn(self.initial, job(left, 'a'), samples(left, EXAM))
        b = self.learn(a['state'], job(right, 'b'), samples(right, EXAM))
        self.assertEqual((b['reason'], b['operation'], b['operator']), ('accepted', 'rebind', a['operator']))
        state = b['state']
        self.assertEqual(self.predict(self.bound, state, 'b'), [right(*p) for p in AUDIT])
        self.assertEqual(self.predict(self.unbound, state, b['operator']), [left(*p) for p in AUDIT])

    def test_exhausted_budget_rolls_back_the_candidate_without_reading_holdouts(self):
        tiny = Evaluator().run(IMPORT + 'A.create(2,1)')
        result = self.learn(tiny, job(joint), samples(joint, EXAM))
        self.assertEqual((result['reason'], result['tried'], result['candidates']), ('budget', 1, 3))
        self.assertFalse(self.calls)
        self.assertEqual(result['state']['bank']['nodes'], [])
        self.assertEqual(result['state']['policy']['history'][-1]['outcome'], 'exhausted')

    def test_incorrect_holdout_cannot_reselect_or_publish_a_candidate(self):
        tests = samples(joint, EXAM)
        good = self.learn(self.initial, job(joint), tests)
        tests[-1]['y'] += 1
        bad = self.learn(self.initial, job(joint), tests)
        self.assertEqual((good['reason'], bad['reason']), ('accepted', 'holdout'))
        for field in ('plan', 'tried'):
            self.assertEqual(good[field], bad[field])
        self.invalid(self.predict, self.bound, bad['state'], NAME)
        self.invalid(self.predict, self.unbound, bad['state'], good['operator'])

    def test_no_exam_on_an_unrepresentable_target(self):
        # Every current primitive vanishes at the origin.
        def shifted(x, y):
            return 1 + joint(x, y)

        r = self.learn(self.initial, job(shifted), samples(shifted, EXAM))
        self.assertFalse(r['accepted'])
        self.assertFalse(self.calls)
        self.assertEqual(r['state']['bank']['nodes'], self.initial['bank']['nodes'])
        self.invalid(self.predict, self.bound, r['state'], NAME)

    def test_invalid_training_data_never_reaches_the_live_exam(self):
        for width in (0, 5, True, 2.0):
            self.invalid(Evaluator().run, self.create, {'input': width})
        rows = samples(joint)
        for task in [
            job(joint, ''),
            job(joint, '   '),
            job(joint, 'x' * 65),
            dict(job(joint), extra=1),
            job(joint, points=TRAIN[:2]),
            job(joint, points=TRAIN + EXAM),
            *[
                dict(name=NAME, train=rows[:-1] + [entry])
                for entry in [
                    dict(x=[1.0, -0.0], y=1),
                    dict(x=[2], y=4),
                    dict(x=[2, True], y=4),
                    dict(x=[2, 3], y=True),
                    dict(x=[2, 3], y=2**53),
                    dict(x=[2, 3], y=25, extra=0),
                ]
            ],
        ]:
            with self.subTest(task=task):
                self.invalid(self.learn, self.initial, task, samples(joint, EXAM))
                self.assertEqual(self.calls, [])

    def test_exam_must_be_independent_well_formed_and_nonempty(self):
        for tests in (
            [],
            samples(joint, EXAM) * 2,
            samples(joint, [(0.0, 1)]),
            samples(joint, [(i, 8) for i in range(7)]),
            [dict(x=[3], y=9)],
            [dict(x=[7, True], y=64)],
            [dict(x=[3, -2], y=False)],
        ):
            with self.subTest(tests=tests):
                self.invalid(self.learn, self.initial, job(joint), tests)
                self.assertEqual(self.calls, [NAME])

    def test_no_callable_can_be_persisted_in_a_checkpoint(self):
        learned = self.learn(self.initial, job(joint), samples(joint, EXAM))
        data = dict(state=learned['state'], key=learned['operator'], name=NAME)
        for expr in ('A.operator(input.state,input.key)', 'A.compile(input.state,input.name)'):
            with self.subTest(expr=expr):
                src = IMPORT + 'process_step({state:input.state,callback:' + expr + '})'
                self.invalid(Evaluator().run, src, {'input': data})
        for patch in (dict(extra=True), dict(schema=True), dict(bank={}), dict(policy={})):
            self.invalid(self.learn, dict(self.initial, **patch), job(joint), samples(joint, EXAM))
            self.assertEqual(self.calls, [])
