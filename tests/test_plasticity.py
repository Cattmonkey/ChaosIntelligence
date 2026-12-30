"""Numerical and structural contracts of the append-only neural module bank."""
from copy import deepcopy
from itertools import combinations
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_neural import coordinates, reference


IMPORT = 'import "std/plasticity" as P; '
AXES = [(1, 0), (-1, 0), (0, 1), (0, -1)]
CHECK = [(2, 1), (-1, 2)]


def linear(a, b):
    return [dict(weights=[[a, b]], bias=[0], activation='linear')]


def route(i, j=None, sign=1):
    return dict(left=i, right=j, sign=sign)


def bank(*slopes, capacity=3):
    return dict(schema=1, generation=len(slopes), seed=linear(0, 0), capacity=capacity,
                modules=[linear(*s) for s in slopes],
                routes={str(i): route(i) for i in range(len(slopes))})


def task(a, b, name='new', train=AXES, holdout=CHECK):
    def rows(points):
        return [dict(x=[x, y], y=a*x+b*y) for x, y in points]
    return dict(name=name, train=rows(train), holdout=rows(holdout))


class PlasticityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.create = ProgramBundle(IMPORT + 'P.create(input.seed,capacity=input.capacity)')
        cls.learn = ProgramBundle(IMPORT + '''
            await P.learn(input.state, input.task, rate=input.rate, tolerance=input.tolerance,
                          budget=input.budget, plasticity=input.plasticity)
        ''')
        cls.predict = ProgramBundle(IMPORT + 'P.compile(input.state,input.name)(input.x)')
        cls.readout = ProgramBundle(IMPORT + 'map(P.readout(input.state,input.names),input.xs)')

    def train(self, state, job, *, rate=.5, tolerance=0, budget=8, plasticity=None):
        args = dict(state=state, task=job, rate=rate, tolerance=tolerance,
                    budget=budget, plasticity=plasticity)
        return Evaluator().run(self.learn, {'input': args})

    def reject(self, source, **args):
        with self.assertRaises(LanguageError) as error:
            Evaluator().run(source, {'input': args})
        self.assertNotIsInstance(error.exception, ResourceLimit)

    def test_growing_a_residual_preserves_every_existing_route_and_weight(self):
        base = Evaluator().run(self.create, {'input': dict(seed=linear(0, 0), capacity=3)})
        self.assertEqual(base, bank())
        x = self.train(base, task(1, 0, '0'))
        self.assertEqual((x['operation'], x['state']), ('grow', bank((1, 0))))
        y = self.train(x['state'], task(0, 1, '1'))
        self.assertEqual((y['operation'], y['state']), ('grow', bank((1, 0), (0, 1))))
        old = deepcopy(y['state'])
        result = self.train(y['state'], task(.25, 1, 'blend'))
        self.assertEqual(y['state'], old)
        self.assertEqual((result['operation'], result['route'], result['updates']),
                         ('residual', route(1, 2), 4))
        expected = dict(old, generation=3, modules=old['modules']+[linear(.25, 0)],
                        routes=dict(old['routes'], blend=route(1, 2)))
        self.assertEqual(result['state'], expected)
        # Run a shared readout twice to detect cached predictions escaping one call.
        q = dict(state=result['state'], names=['blend', '1'], xs=[[4, 3], [-2, -1]])
        self.assertEqual(Evaluator().run(self.readout, {'input': q}), [
            dict(active=[1, 2], outputs={'blend': 4, '1': 3}),
            dict(active=[1, 2], outputs={'blend': -1.5, '1': -1})])
        for name, value in [('0', -8), ('1', 1), ('blend', -1)]:
            args = dict(state=result['state'], name=name, x=[-8, 1])
            self.assertEqual(Evaluator().run(self.predict, {'input': args}), value)

    def test_full_bank_zero_budget_selects_cheapest_eligible_route_by_training_loss(self):
        slopes = [(1, 0), (0, 1), (2, 0), (0, 3)]
        state = bank(*slopes, capacity=4)
        # Enumerate every legal signed pair using the analytic sensor slopes.
        possible = [(route(i), a, b) for i, (a, b) in enumerate(slopes)]
        for i, j in combinations(range(len(slopes)), 2):
            for u, v, sign in [(i, j, 1), (i, j, -1), (j, i, -1)]:
                a, b = slopes[u]
                c, d = slopes[v]
                possible.append((route(u, v, sign), a+sign*c, b+sign*d))
        # A tolerant single can beat an exact pair. When both sign orientations
        # are needed, a subtraction must preserve its operand order.
        for a, b, tol in [(1, 1, 1), (1.75, 0, .75), (1, 1, 0), (2, -3, 0),
                          (-2, 3, 0), (1.75, 1, .75), (5, 7, 0)]:
            with self.subTest(a=a, b=b, tolerance=tol):
                job = task(a, b)
                result = self.train(state, job, budget=0, tolerance=tol)
                self.assertEqual(result['updates'], 0)
                choices = []
                for connection, p, q in possible:
                    deviations = [abs((p-a)*x+(q-b)*y) for x, y in AXES]
                    if max(deviations) <= tol:
                        key = (connection['right'] is not None, sum(d*d for d in deviations))
                        choices.append((key, connection, p, q))
                if not choices:
                    self.assertEqual((result['reason'], result['route'], result['state']),
                                     ('capacity', None, state))
                    continue
                _, chosen, p, q = min(choices, key=lambda t: t[0])
                errors = [abs((p-a)*x+(q-b)*y) for x, y in CHECK]
                self.assertEqual(result['route'], chosen)
                self.assertEqual(result['trainError'], max(abs(p-a), abs(q-b)))
                self.assertEqual(result['operation'], 'reuse' if chosen['right'] is None else 'compose')
                self.assertEqual(result['errors'], errors)
                self.assertEqual(result['accepted'], max(errors) <= tol)
                self.assertEqual(result['state']['modules'], state['modules'])

    def test_eligibility_uses_worst_residual_before_ranking_by_total_loss(self):
        # The first module has lower squared loss but misses the axis bound.
        state = bank((1.25, 0), (1, 1))
        result = self.train(state, task(0, 0, holdout=[(1, -1), (-1, 1)]),
                            tolerance=1, budget=0)
        self.assertEqual((result['accepted'], result['route'], result['trainError']),
                         (True, route(1), 1))

    def test_last_slot_and_maximum_examples_are_admitted_exactly_once(self):
        initial = dict(bank((1, 0), capacity=1), generation=7, routes={str(i): route(0) for i in range(7)})
        job = task(1, 0, train=AXES+[(1, 1), (-1, 1), (1, -1), (-1, -1)],
                   holdout=CHECK+[(4, -3), (-8, 9), (2, -1), (0, 0)])
        result = self.train(initial, job, budget=0)
        self.assertEqual((result['operation'], result['updates'], result['errors']), ('reuse', 0, [0]*6))
        next_state = result['state']
        self.assertEqual(next_state['generation'], 8)
        self.assertEqual(next_state['routes'], dict(initial['routes'], new=route(0)))
        with self.assertRaises(LanguageError):
            self.train(next_state, dict(job, name='overflow'))

    def test_a_tie_with_zero_does_not_add_an_unnecessary_dependency(self):
        result = self.train(bank((1, 0)), task(.5, 0))
        self.assertEqual((result['operation'], result['route']), ('grow', route(1)))
        self.assertEqual(result['state']['modules'][1], linear(.5, 0))

    def test_validation_cannot_break_training_tie_or_trigger_retry(self):
        state = bank((1, 0), (0, 1))
        train = [(1, 1), (-1, -1)]
        yes = self.train(state, task(1, 0, train=train))
        no = self.train(state, task(0, 1, train=train))
        for field in ['operation', 'route', 'updates', 'tried', 'trainError']:
            self.assertEqual(yes[field], no[field])
        self.assertEqual((yes['accepted'], no['accepted'], no['route']), (True, False, route(0)))
        self.assertEqual((no['reason'], no['errors'], no['state']), ('holdout', [1, 3], state))
        # A newly fitted network also stays out of the bank on rejection.
        job = task(1, 0)
        job['holdout'][-1]['y'] += 1
        rejected = self.train(bank(), job, tolerance=.5)
        self.assertEqual((rejected['reason'], rejected['updates'], rejected['errors'], rejected['state']),
                         ('holdout', 4, [0, 1], bank()))

    def test_insufficient_budget_and_failed_training_never_read_holdout_for_selection(self):
        state = bank((1, 0))
        skipped = self.train(state, task(1, .5), budget=3)
        self.assertEqual((skipped['reason'], skipped['updates'], skipped['route']), ('budget', 0, None))
        frozen = self.train(state, task(1, .5), budget=4, plasticity=[0])
        self.assertEqual((frozen['reason'], frozen['updates'], frozen['trainError']), ('training', 4, .5))
        for r in [skipped, frozen]:
            self.assertEqual((r['accepted'], r['state'], r['errors']), (False, state, []))

    def test_non_linear_layer_rates_match_sequential_central_differences(self):
        seed = [dict(weights=[[.5, -.25], [-.5, .75]], bias=[.1, -.3], activation='softsign'),
                dict(weights=[[.4, -.2]], bias=[.05], activation='linear')]
        state = Evaluator().run(self.create, {'input': dict(seed=seed, capacity=1)})
        job = task(.25, -.125, train=[(.5, -.25), (0, .5)], holdout=[(-.5, -.25)])
        rate, factors, eps = .15, [.5, 0], 1e-6
        expected = deepcopy(seed)
        for sample in job['train']:
            def loss():
                return (reference(expected, sample['x'])-sample['y'])**2/2
            changes = []
            for layer, factor in zip(expected, factors):
                for row in coordinates(layer):
                    for i, value in enumerate(row):
                        row[i] = value + eps
                        plus = loss()
                        row[i] = value - eps
                        minus = loss()
                        row[i] = value
                        changes.append((row, i, rate*factor*(plus-minus)/(2*eps)))
            for row, i, delta in changes:
                row[i] -= delta
        result = self.train(state, job, tolerance=1, rate=rate, plasticity=factors)
        self.assertTrue(result['accepted'])
        trained = result['state']['modules'][0]
        self.assertEqual(trained[1], seed[1])
        self.assertNotEqual(trained[0], seed[0])
        for a, b in zip(coordinates(expected[0]), coordinates(trained[0])):
            for value, actual in zip(a, b):
                self.assertAlmostEqual(value, actual, places=9)

    def test_check_all_network_shapes_and_reject_corrupt_unused_routes(self):
        layer = linear(1, 0)[0]
        for invalid in [[], [layer]*4, [layer, layer], [dict(layer, activation='unknown')],
                        [dict(layer, weights=[[0]*5])], [dict(layer, weights=[[True, 1]])],
                        [dict(layer, bias=[0, 0], weights=[[1], [2]])], [dict(layer, extra=1)]]:
            with self.subTest(seed=invalid):
                self.reject(self.create, seed=invalid, capacity=1)
        for n in [0, 5, True]:
            self.reject(self.create, seed=[layer], capacity=n)
        state = bank((1, 0), (0, 1))
        for bad in [dict(state, generation=1), dict(state, schema=True), dict(state, capacity=1),
                    dict(state, modules=state['modules']+[linear(1, 1)]),
                    dict(state, modules=[linear(1, 0), [dict(layer, activation='relu')]])]:
            self.reject(self.predict, state=bad, name='0', x=[1, 0])
        for bad in [route(-1), route(2), route(True), route(1, 1), route(1, -1),
                    route(1, 0, 0), route(1, None, -1), dict(route(1), extra=1)]:
            broken = dict(state, routes={'0': route(0), '1': bad})
            self.reject(self.predict, state=broken, name='0', x=[1, 0])
        for names in [[], ['0', '0'], ['missing']]:
            self.reject(self.readout, state=state, names=names, xs=[[0, 0]])

    def test_invalid_jobs_and_controls_rejected_even_on_reuse(self):
        state = bank((1, 0))
        job = task(1, 0)
        duplicate = [dict(x=[1.0, -0.0], y=1)]
        for bad in [dict(job, name='0'), dict(job, name=' '), dict(job, name='x'*65),
                    dict(job, train=job['train'][:1]), dict(job, train=job['train']*3),
                    dict(job, holdout=[]), dict(job, holdout=job['holdout']*4),
                    dict(job, holdout=duplicate), dict(job, holdout=job['train'][:1]),
                    dict(job, train=job['train']*2), dict(job, holdout=job['holdout']*2),
                    dict(job, holdout=[dict(x=[0, 2], y=False)]),
                    dict(job, holdout=[dict(x=[True, 2], y=1)]),
                    dict(job, holdout=[dict(x=[0], y=1)]), dict(job, extra=1)]:
            with self.subTest(task=bad), self.assertRaises(LanguageError):
                self.train(state, bad)
        for controls in [dict(rate=0), dict(tolerance=-1), dict(budget=9), dict(budget=-1),
                         dict(plasticity=[]), dict(plasticity=[True]), dict(plasticity=[1.1])]:
            with self.subTest(controls=controls), self.assertRaises(LanguageError):
                self.train(state, job, **controls)
