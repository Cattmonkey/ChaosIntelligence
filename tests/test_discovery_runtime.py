"""Observe the public discovery loop through live Chaos callbacks."""
from copy import deepcopy
from itertools import combinations
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import Native, ResourceLimit
from chaos.modules import ProgramBundle


IMPORT = 'import "std/discovery" as D; '
STEP = '''
    fn observe(x) { sensor(x) }
    fn examine(name) { exam(name) }
    await D.step(input.state,observe,examine,budget=input.budget,limit=input.limit)
'''
NAME = '传感器 "); throw "not code'


def axes(width):
    return [[0]*width] + [[int(i == j) for i in range(width)] for j in range(width)]


class DiscoveryRuntime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.create = ProgramBundle(IMPORT + 'D.create(input)')
        cls.plan = ProgramBundle(IMPORT + 'D.plan(input.state,budget=input.budget)')
        cls.sync = ProgramBundle(IMPORT + STEP)
        cls.asynchronous = ProgramBundle(IMPORT + STEP.replace('fn ', 'async fn '))
        cls.predict = ProgramBundle('import "std/plasticity" as P; P.compile(input.bank,input.name)(input.x)')

    def start(self, width):
        return Evaluator().run(self.create, {'input': width})

    def step(self, state, sensor, tests=None, *, budget=2, limit=12, asynchronous=False):
        self.seen, self.exams = [], []

        def observe(x):
            self.seen.append(x)
            return sensor(x)

        def examine(name):
            self.exams.append(name)
            return tests

        original = deepcopy(state)
        e = Evaluator()
        args = dict(state=state, budget=budget, limit=limit)
        program = self.asynchronous if asynchronous else self.sync
        r = e.run(program, dict(input=args, sensor=Native('sensor', observe, e), exam=Native('exam', examine, e)))
        self.assertEqual(state, original)
        self.assertEqual(r['queries'], len(self.seen))
        self.assertEqual(self.exams, [r['name']] if r['reason'] in ('accepted', 'holdout') else [])
        self.assertEqual(r['accepted'], r['reason'] == 'accepted')
        self.assertEqual(r['state']['turn'], state['turn'] + 1)
        expected = state['turn'] + 1 if r['accepted'] else state['adoptedAt']
        self.assertEqual(r['state']['adoptedAt'], expected)
        if not r['accepted']:
            self.assertEqual(r['state']['bank'], state['bank'])
        return r

    def reject(self, fn, *args, **kwargs):
        with self.assertRaises(LanguageError) as exc:
            fn(*args, **kwargs)
        self.assertNotIsInstance(exc.exception, ResourceLimit)

    def test_quiet_probes_rotate_then_success_prioritizes_the_pair(self):
        def sensor(x):
            return {NAME: -2*x[1]*x[2]}

        initial = self.start(3)
        self.assertEqual(initial['order'], [[0, 1], [0, 2], [1, 2]])
        quiet = self.step(initial, sensor)
        self.assertEqual((quiet['reason'], quiet['pair'], quiet['tried']), ('quiet', None, 0))
        self.assertEqual(quiet['probes'], [[0, 1], [0, 2]])
        self.assertCountEqual(self.seen, axes(3) + [[1, 1, 0], [1, 0, 1]])
        self.assertEqual(quiet['state']['order'], [[1, 2], [0, 1], [0, 2]])

        data = dict(state=quiet['state'], budget=2)
        plan = Evaluator().run(self.plan, {'input': data})
        self.assertEqual(plan, dict(base=axes(3), order=[[1, 2], [0, 1]], mixed=[[0, 1, 1], [1, 1, 0]]))
        tests = [dict(x=[3, -2, 4], y=16)]
        r = self.step(quiet['state'], sensor, tests, asynchronous=True)
        self.assertEqual((r['reason'], r['name'], r['pair']), ('accepted', NAME, [1, 2]))
        self.assertEqual((r['probes'], r['queries'], r['errors']), ([[1, 2]], 5, [0]))
        self.assertCountEqual(self.seen, plan['base'] + plan['mixed'][:1])
        self.assertEqual(r['architecture']['weights'], [-.5, .5])
        self.assertEqual(r['state']['order'][0], [1, 2])
        sample = dict(bank=r['state']['bank'], name=NAME, x=[99, .25, -7])
        self.assertEqual(Evaluator().run(self.predict, {'input': sample}), 3.5)

        # A later environment changes the interacting pair. The earlier
        # lesson supplies the order but cannot answer for the new sensor.
        changed = self.step(r['state'], lambda x: {NAME: x[0]*x[1]}, [dict(x=[-3, 2, 1], y=-6)])
        self.assertEqual((changed['reason'], changed['probes']), ('accepted', [[1, 2], [0, 1]]))
        self.assertEqual(changed['state']['order'], [[0, 1], [0, 2], [1, 2]])

    def test_all_six_pairs_are_reachable_and_only_probed_once(self):
        r = self.step(self.start(4), lambda x: dict(a=x[2]*x[3]),
                      [dict(x=[5, -1, 3, -i], y=-3*i) for i in range(1, 7)], budget=6, limit=64)
        pairs = list(combinations(range(4), 2))
        self.assertEqual((r['reason'], r['queries'], r['pair']), ('accepted', 11, [2, 3]))
        self.assertEqual(r['probes'], [list(p) for p in pairs])
        self.assertCountEqual(self.seen, axes(4) + [[int(i in p) for i in range(4)] for p in pairs])

    def test_affine_response_cancels_and_excess_probe_budget_is_unused(self):
        r = self.step(self.start(2), lambda x: dict(a=7 + 2*x[0] - 3*x[1]), budget=6)
        self.assertEqual((r['reason'], r['probes'], r['queries']), ('quiet', [[0, 1]], 4))

    def test_nonzero_single_axis_readings_also_allow_a_relu_candidate(self):
        def sensor(x):
            return dict(signal=3*max(0, x[0]-x[1]))

        tests = [dict(x=[-1, 2], y=0), dict(x=[2, -3], y=15)]
        r = self.step(self.start(2), sensor, tests)
        self.assertEqual((r['reason'], r['architecture']['activation']), ('accepted', 'relu'))

    def test_budget_and_training_failures_never_request_test_labels(self):
        state = self.start(3)
        short = self.step(state, lambda x: dict(a=x[0]*x[1]), limit=1)
        self.assertEqual((short['reason'], short['tried']), ('budget', 1))
        # No bias-free model can fit this nonzero intercept.
        missing = self.step(state, lambda x: dict(a=1+x[0]*x[1]))
        self.assertEqual((missing['reason'], missing['pair']), ('training', [0, 1]))
        for r in (short, missing):
            self.assertEqual(r['probes'], [[0, 1]])
            self.assertNotEqual(r['state']['order'][0], [0, 1])

    def test_exam_can_veto_only_the_selected_candidate_and_keeps_old_bank(self):
        old = self.step(self.start(3), lambda x: dict(old=x[0]*x[1]), [dict(x=[3, 4, 0], y=12)])

        def sensor(x):
            return dict(new=x[0]*x[2])

        good = self.step(old['state'], sensor, [dict(x=[-3, 1, 2], y=-6)])
        bad = self.step(old['state'], sensor, [dict(x=[-3, 1, 2], y=-5)])
        self.assertEqual((good['reason'], bad['reason'], bad['errors']), ('accepted', 'holdout', [1]))
        for k in ('pair', 'probes', 'tried', 'architecture'):
            self.assertEqual(bad[k], good[k])
        self.assertEqual(list(bad['state']['bank']['routes']), ['old'])
        self.assertEqual(list(good['state']['bank']['routes']), ['new'])

    def test_exam_cannot_reuse_baseline_selected_or_earlier_quiet_probes(self):
        state = self.start(4)
        for point in ([0]*4, [0, 1, 0, 0], [0, 0, 1, 1], [1.0, 1, -0.0, 0]):
            with self.subTest(point=point):
                self.reject(self.step, state, lambda x: dict(a=x[2]*x[3]),
                            [dict(x=point, y=point[2]*point[3])], budget=6)
                self.assertEqual(self.exams, ['a'])

    def test_malformed_state_or_budget_stops_before_any_callbacks(self):
        for width in (1, 5, True, 2.0):
            with self.subTest(width=width):
                self.reject(self.start, width)
        state = self.start(3)
        for patch in (dict(misses=1), dict(turn=1, misses=3), dict(misses=False),
                      dict(schema=2), dict(extra=1), dict(turn=-1), dict(turn=True),
                      dict(adoptedAt=1), dict(turn=1, adoptedAt=1), dict(adoptedAt=False),
                      dict(width=4), dict(bank={}), dict(order=[[0, 1]]),
                      dict(order=[[1, 0], [0, 2], [1, 2]]), dict(order=[[0, 1], [0, 1], [1, 2]]),
                      dict(order=[[False, 1], [0, 2], [1, 2]])):
            with self.subTest(patch=patch):
                self.reject(self.step, dict(state, **patch), lambda x: dict(a=0))
                self.assertEqual((self.seen, self.exams), ([], []))
        for option in (dict(budget=0), dict(budget=7), dict(budget=True),
                       dict(limit=0), dict(limit=65), dict(limit=1.5)):
            with self.subTest(option=option):
                self.reject(self.step, state, lambda x: dict(a=0), **option)
                self.assertEqual((self.seen, self.exams), ([], []))

    def test_invalid_mixed_sample_cannot_steer_the_next_probe(self):
        state = self.start(3)
        for value in (None, {}, dict(a=1, b=1), dict(b=1), dict(a=True), dict(a=2**53), [1]):
            with self.subTest(value=value):
                self.reject(self.step, state, lambda x: value if sum(x) > 1 else dict(a=0))
                self.assertEqual(self.exams, [])
                self.assertCountEqual(self.seen, axes(3) + [[1, 1, 0]])
