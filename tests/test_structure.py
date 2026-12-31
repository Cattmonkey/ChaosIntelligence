"""Black-box tests for transferring projections into a new Chaos network."""

from copy import deepcopy
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_curriculum import IMPORT, observations
from tests.test_plasticity import AXES, IMPORT as PLASTICITY, bank, linear, route


POINTS = [(1, 1), (1, -1), (-1, 1), (-1, -1), (1, 0), (0, 1)]
HOLDOUT = [(3, -2), (-2, -4)]
NAME = '乘积"); throw "not code'
SEARCH = '''
    var calls = [];
    fn examine(name) { calls=append(calls,name); input.tests[name] }
    let r = await U.explore(input.state,input.rows,examine,capacity=input.capacity,limit=input.limit);
    [r,calls]
'''


def product(x, y):
    return x*y


def samples(fn, points=HOLDOUT):
    return [dict(x=[x, y], y=fn(x, y)) for x, y in points]


def window(fn=product, name=NAME, points=POINTS):
    return [dict(x=[x, y], signals={name: fn(x, y)}) for x, y in points]


def projections(capacity=3):
    # Neither direction is a standalone module. Both have to be recovered
    # from the signed paths, even though the raw input axes are available.
    return dict(bank((1, 0), (0, 1), capacity=capacity), generation=4,
                routes=dict(plus=route(0, 1), minus=route(0, 1, -1), x=route(0), y=route(1)))


class StructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.create = ProgramBundle(IMPORT + 'U.create(input)')
        cls.search = ProgramBundle(IMPORT + SEARCH)
        cls.async_search = ProgramBundle(IMPORT + SEARCH.replace('fn examine', 'async fn examine'))
        cls.read = ProgramBundle(PLASTICITY + 'map(P.readout(input.bank,keys(input.bank.routes)),input.points)')
        cls.snapshot = ProgramBundle(PLASTICITY + 'P.snapshot(input)')
        cls.plan = ProgramBundle(IMPORT + 'U.plan(input.state,input.rows)')

    def start(self, prior):
        return Evaluator().run(self.create, {'input': prior})

    def explore(self, state, rows, tests=None, *, capacity=None, limit=48, asynchronous=False):
        original = deepcopy(state)
        args = dict(state=state, rows=rows, tests=tests or {}, capacity=capacity, limit=limit)
        program = self.async_search if asynchronous else self.search
        r, called = Evaluator().run(program, {'input': args})
        self.assertEqual(original, state)
        self.assertEqual(called, [r['name']] if r['reason'] in ('accepted', 'holdout') else [])
        self.assertEqual(r['accepted'], r['reason'] == 'accepted')
        self.assertLessEqual(r['tried'], limit)
        if r['accepted']:
            self.assertEqual(r['operation'], 'structure')
            self.assertEqual(r['state']['turn'], state['turn']+1)
            self.assertEqual(r['state']['bank']['generation'], state['bank']['generation']+1)
        else:
            self.assertEqual(r['state']['bank'], original['bank'])
        return r

    def outputs(self, prior, points):
        data = dict(bank=prior, points=[list(p) for p in points])
        return [p['outputs'] for p in Evaluator().run(self.read, {'input': data})]

    def reject(self, function, *args, **kwargs):
        with self.assertRaises(LanguageError) as exc:
            function(*args, **kwargs)
        self.assertNotIsInstance(exc.exception, ResourceLimit)

    def test_signed_task_projections_learn_product_and_freeze_existing_routes(self):
        prior = projections()
        r = self.explore(self.start(prior), window(), {NAME: samples(product)}, asynchronous=True)
        self.assertEqual((r['reason'], r['name'], r['errors']), ('accepted', NAME, [0, 0]))
        architecture = r['architecture']
        self.assertEqual(architecture['activation'], 'square')
        terms = [(s['task'], s['axis'], a)
                 for s, a in zip(architecture['sources'], architecture['weights'])]
        self.assertCountEqual(terms, [('plus', None, .25), ('minus', None, -.25)])
        result = r['state']['bank']
        self.assertEqual((result['schema'], result['mixed'], result['capacity']), (2, True, 3))
        self.assertEqual(result['modules'][:-1], prior['modules'])
        self.assertEqual(result['seed'], prior['seed'])
        self.assertEqual(result['routes'], dict(prior['routes'], **{NAME: route(2)}))
        points = [(-5, 3), (2.5, -4), (0, 0), (.25, .125)]
        expected = [{NAME: x*y, 'plus': x+y, 'minus': x-y, 'x': x, 'y': y} for x, y in points]
        self.assertEqual(self.outputs(result, points), expected)
        plan = Evaluator().run(self.plan, {'input': dict(state=r['state'], rows=window())})
        self.assertEqual(plan['reason'], 'mastered')

    def test_new_module_can_supply_a_different_task_in_a_full_bank_without_sgd(self):
        state = self.explore(self.start(projections()), window(), {NAME: samples(product)})['state']
        prior = state['bank']
        fn = lambda x, y: x*y+x
        job = dict(name='offset', train=samples(fn, POINTS), holdout=samples(fn))
        src = PLASTICITY + 'await P.learn(input.bank,input.job,budget=0)'
        r = Evaluator().run(src, {'input': dict(bank=prior, job=job)})
        self.assertEqual((r['accepted'], r['operation'], r['updates']), (True, 'compose', 0))
        self.assertEqual(r['state']['modules'], prior['modules'])
        self.assertEqual(r['state']['routes']['offset'], route(0, 2))
        outputs = self.outputs(r['state'], [(-2, .5)])[0]
        self.assertEqual((outputs[NAME], outputs['offset']), (-1, -3))

    def test_prior_closure_and_ordinary_curriculum_survive_the_schema_change(self):
        src = IMPORT + PLASTICITY + '''
            let old = P.compile(input.state.bank,"plus");
            fn examine(name) { input.tests }
            let r = await U.explore(input.state,input.rows,examine);
            [old([2,-3]),r.state]
        '''
        args = dict(state=self.start(projections()), rows=window(points=POINTS[:5]), tests=samples(product))
        old, state = Evaluator().run(src, {'input': args})
        self.assertEqual(old, -1)
        self.assertEqual(state['bank']['schema'], 2)
        self.assertEqual(self.outputs(state['bank'], [(2, -3)])[0]['plus'], old)
        self.assertEqual(Evaluator().run(self.snapshot, {'input': state['bank']}), state['bank'])

    def test_transfer_depends_on_projections_and_sufficient_training_evidence(self):
        no_prior = self.explore(self.start(bank()), window())
        zero = self.explore(self.start(projections()), window(points=AXES))
        for result in (no_prior, zero):
            self.assertEqual((result['reason'], result['architecture'], result['errors']),
                             ('training', None, []))
        # Distinct off-axis inputs still do not identify two output weights.
        sparse = self.explore(self.start(projections()), window(points=[(1, 1), (2, -2)]))
        self.assertFalse(sparse['accepted'])

    def test_axis_sources_and_nonunit_coefficients_are_inferred_from_data(self):
        start = self.start(bank())
        for activation, axis, scale, fn in (
            ('square', 0, -2, lambda x, y: -2*x*x),
            ('relu', 1, 3, lambda x, y: 3*max(y, 0)),
            ('linear', 0, .5, lambda x, y: .5*x),
        ):
            with self.subTest(activation=activation):
                r = self.explore(start, window(fn, 'same'), {'same': samples(fn)})
                self.assertTrue(r['accepted'])
                self.assertEqual(r['architecture']['activation'], activation)
                self.assertEqual(r['architecture']['sources'], [dict(task=None, axis=axis)])
                self.assertEqual(r['architecture']['weights'], [scale])
                for x, y in [(-3, 3), (1.5, -2.5)]:
                    self.assertEqual(self.outputs(r['state']['bank'], [(x, y)])[0]['same'], fn(x, y))

    def test_holdout_can_only_veto_a_frozen_proposal(self):
        start = self.start(projections(capacity=2))
        good = self.explore(start, window(), {NAME: samples(product)}, capacity=4)
        bad = self.explore(start, window(), {NAME: samples(lambda x, y: x*y+1)}, capacity=4)
        self.assertEqual((good['accepted'], good['state']['bank']['capacity']), (True, 4))
        self.assertEqual((bad['reason'], bad['errors']), ('holdout', [1, 1]))
        for k in ('name', 'architecture', 'operation', 'tried', 'updates'):
            self.assertEqual(good[k], bad[k])
        self.assertEqual(bad['state']['bank'], start['bank'])
        retry = self.explore(bad['state'], window(), capacity=4)
        self.assertEqual((retry['reason'], retry['state']), ('blocked', bad['state']))

    def test_capacity_and_search_limit_block_review_before_any_exam(self):
        start = self.start(projections(capacity=2))
        full = self.explore(start, window())
        self.assertEqual((full['reason'], full['tried']), ('capacity', 0))
        self.assertEqual(self.explore(full['state'], window())['reason'], 'blocked')
        short = self.explore(full['state'], window(), capacity=3, limit=1)
        self.assertEqual((short['reason'], short['tried']), ('budget', 1))
        self.assertEqual(self.explore(short['state'], window(), capacity=3, limit=1)['reason'], 'blocked')
        enough = self.explore(short['state'], window(), {NAME: samples(product)}, capacity=3, limit=64)
        self.assertTrue(enough['accepted'])
        exact = self.explore(start, window(), {NAME: samples(product)}, capacity=3, limit=enough['tried'])
        self.assertEqual(exact['state']['bank'], enough['state']['bank'])

    def test_mastery_drift_and_terminal_limits_never_request_an_exam(self):
        start = self.start(projections())
        self.assertEqual(self.explore(start, observations(dict(x=(1, 0))))['reason'], 'mastered')
        drift = window()
        for row in drift:
            row['signals']['plus'] = sum(row['x']) + 1
        self.assertEqual(self.explore(start, drift)['reason'], 'drift')
        full = dict(bank((1, 0)), generation=8, routes={str(i): route(0) for i in range(8)})
        self.assertEqual(self.explore(self.start(full), window())['reason'], 'limit')
        history = [dict(name='other', generation=0, budget=4, reason='training') for _ in range(9)]
        end = dict(start, turn=2**53-1, history=history)
        self.assertEqual(self.explore(end, window())['reason'], 'limit')

    def test_bad_controls_or_windows_fail_before_search(self):
        start = self.start(projections())
        for limit in (0, 65, 1.5, True):
            with self.subTest(limit=limit):
                self.reject(self.explore, start, window(), {NAME: samples(product)}, limit=limit)
        for capacity in (2, 5, 3.5, True):
            with self.subTest(capacity=capacity):
                self.reject(self.explore, start, window(), {NAME: samples(product)}, capacity=capacity)
        bad = window()
        bad[-1]['x'] = [1.0, -0.0]
        for rows in ([], bad, window(points=[(2**53, 1), (2, 3)]), window(lambda x,y: True)):
            self.reject(self.explore, start, rows)
        self.reject(self.explore, dict(start, turn=1), window(), {NAME: samples(product)})

    def test_review_inputs_must_be_independent_and_numeric(self):
        start = self.start(bank())
        for tests in ([], [dict(x=[1.0, -0.0], y=1)], [dict(x=[2], y=4)],
                      [dict(x=[3, True], y=9)], [dict(x=[2, 3], y=True)],
                      [dict(x=[2, 3], y=4), dict(x=[2, 3.0], y=4)]):
            self.reject(self.explore, start, window(lambda x, y: x*x), {NAME: tests})

    def test_mixed_marker_and_compatible_input_width_are_required(self):
        initial = projections()
        candidate = linear(1, 0)
        candidate[0]['activation'] = 'relu'
        prior = dict(initial, generation=5, modules=initial['modules']+[candidate],
                     routes=dict(initial['routes'], extra=route(2)))
        good = dict(prior, schema=2, mixed=True)
        self.assertEqual(self.start(good)['bank'], good)
        wrong = [dict(candidate[0], weights=[[1]])]
        for bad in (prior, dict(prior, schema=2), dict(prior, mixed=True),
                    dict(good, mixed=False), dict(good, mixed=1),
                    dict(good, modules=initial['modules']+[wrong])):
            self.reject(self.start, bad)

    def test_ordinary_holdout_failure_can_trigger_one_structural_search(self):
        # A conventional linear learner cannot distinguish x*y from zero on
        # these four axes. Only new measurements can supply evidence of a cross term.
        src = IMPORT + '''
            fn examine(name) { input.tests }
            await U.step(input.state,input.rows,examine,[],[])
        '''
        args = dict(state=self.start(projections()), rows=window(points=AXES),
                    tests=samples(product, [(2, 1), (-2, 2)]))
        prior = Evaluator().run(src, {'input': args})
        self.assertEqual(prior['reason'], 'holdout')
        attempt = self.explore(prior['state'], window(), {NAME: samples(product)})
        self.assertTrue(attempt['accepted'])
        self.assertEqual(attempt['state']['history'][0], prior['state']['history'][0])

    def test_shifted_projection_includes_the_learned_bias(self):
        prior = bank((1, 0))
        prior['modules'][0][0]['bias'] = [2]
        fn = lambda x, y: (x+2)**2
        r = self.explore(self.start(prior), window(fn), {NAME: samples(fn)})
        self.assertEqual(r['reason'], 'accepted')
        self.assertEqual(r['architecture']['sources'], [dict(task='0', axis=None)])
        self.assertEqual(self.outputs(r['state']['bank'], [(-4, 3)])[0], {'0': -2, NAME: 4})

    def test_same_gap_tie_depends_on_names_and_never_spends_two_exams(self):
        start = self.start(bank())
        fn = lambda x, y: max(0, x)
        rows = [dict(x=[x, y], signals=dict(second=fn(x, y), first=fn(x, y))) for x, y in POINTS]
        r = self.explore(start, rows, dict(first=samples(fn)))
        self.assertEqual((r['name'], r['accepted']), ('first', True))
        self.assertEqual(list(r['state']['bank']['routes']), ['first'])

    def test_two_equally_good_projections_cannot_be_chosen_with_exam_labels(self):
        # Both input axes explain these two observations. Two different
        # examiners disagree off the diagonal. Neither can change the search.
        prior = self.start(bank())
        rows = observations(dict(sensor=(1, 0)), points=[(1, 1), (-2, -2)])
        left = self.explore(prior, rows, dict(sensor=samples(lambda x, y: x)))
        right = self.explore(prior, rows, dict(sensor=samples(lambda x, y: y)))
        self.assertEqual(left['architecture'], right['architecture'])
        self.assertEqual(left['tried'], right['tried'])
        self.assertCountEqual([left['reason'], right['reason']], ['accepted', 'holdout'])

    def test_folding_roundoff_cannot_change_the_deployed_function(self):
        # The old route subtracts after computing each big affine value.
        # Its folded projection subtracts biases first. The observed column
        # looks like a perfect match, but the actual network must be replayed.
        a = 10.0**15
        prior = dict(bank((a, 0), (a, 0)), generation=1, routes=dict(offset=route(0, 1, -1)))
        prior['modules'][0][0]['bias'] = [a]
        prior['modules'][1][0]['bias'] = [a+.125]
        rows = window(lambda x, y: -.25 if x == 0 else 0, points=[(0, 0), (2, 1)])
        result = self.explore(self.start(prior), rows)
        self.assertEqual(result['reason'], 'training')

    def test_low_level_review_is_single_use_even_after_rejection(self):
        src = PLASTICITY + '''
            let report = P.survey(input.bank,input.rows,guard=true);
            let trial = report.structure(input.name,3,48);
            let rejected = trial.review(input.bad);
            let blocked = try { trial.review(input.good); false } catch e { true };
            [rejected.reason,blocked]
        '''
        args = dict(bank=bank(), name=NAME, rows=window(lambda x, y: x*x),
                    bad=samples(lambda x, y: x*x+1), good=samples(lambda x, y: x*x))
        self.assertEqual(Evaluator().run(src, {'input': args}), ['holdout', True])

    def test_malformed_feedback_cannot_redirect_future_learning(self):
        limited = self.explore(self.start(projections()), window(), limit=1)['state']
        for edit in (dict(limit=0), dict(limit=True), dict(capacity=5), dict(capacity=False),
                     dict(reason='review'), dict(reason='coverage'), dict(budget=1), dict(extra=0)):
            history = [dict(limited['history'][0], **edit)]
            data = dict(state=dict(limited, history=history), rows=window())
            self.reject(Evaluator().run, self.plan, {'input': data})

    def test_alternating_learning_and_search_terminates_on_a_full_window(self):
        state = self.start(bank((1, 0), capacity=1))
        slopes = {str(i): (i, 0) for i in range(2, 10)}
        rows = observations(slopes, points=[(1, 0), (-1, 0)])
        tests = {name: [dict(x=[2, 0], y=2*a)] for name, (a, _) in slopes.items()}
        step = ProgramBundle(IMPORT + '''
            fn examine(name) { input.tests[name] }
            await U.step(input.state,input.rows,examine,[[1,0],[0,1]],[[3,2]])
        ''')
        # Each mode gets one attempt per name. Ordinary learning tries
        # compaction once too. The two modes must not evict each other's
        # refusals and thereby starve the final channels.
        attempts = [[], []]
        for i in range(20):
            if i % 2:
                r = self.explore(state, rows)
            else:
                r = Evaluator().run(step, {'input': dict(state=state, rows=rows, tests=tests)})
            if r['reason'] == 'capacity':
                attempts[i % 2].append(r['name'])
            if i >= 18:
                self.assertEqual((r['reason'], r['state']), ('blocked', state))
            state = r['state']
        for order in attempts:
            self.assertEqual(order, list(slopes))
        # A new channel replaces a structural attempt, not an ordinary
        # attempt, even when the oldest item belongs to ordinary learning.
        self.assertEqual((state['turn'], len(state['history'])), (17, 17))
        shifted = self.explore(state, window())['state']
        self.assertEqual(shifted['history'], state['history'][:1] + state['history'][2:] +
                         [dict(name=NAME, budget=0, generation=1, capacity=1, limit=48, reason='capacity')])


class FeatureSearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = ProgramBundle('import "std/structure" as S; S.fit(input.x,input.y,limit=input.n)')

    def fit(self, columns, targets, limit=48):
        args = dict(x=columns, y=targets, n=limit)
        return Evaluator().run(self.core, {'input': args})

    def test_prefer_one_projection_over_a_pair_even_if_the_pair_is_linear(self):
        # X1 + X2 also fits, but one square feature is enough.
        result = self.fit([[0, 1, 3], [0, 0, 1], [0, -1, 2]], [0, 1, 4])
        self.assertEqual((result['activation'], result['indices'], result['weights']),
                         ('square', [2], [1]))

    def test_identify_pair_after_zero_rows_and_check_every_remaining_target(self):
        a, b = [0, 1, 2, 1], [0, 0, 0, 1]
        result = self.fit([a, b], [0, 2, 4, -1])
        self.assertEqual((result['activation'], result['indices'], result['weights']),
                         ('linear', [0, 1], [2, -3]))
        bad = self.fit([a, b], [1, 2, 4, -1])
        self.assertEqual(bad['reason'], 'training')

    def test_duplicate_columns_and_small_relative_pivots_do_not_identify_a_pair(self):
        a = [1, 2, 3]
        for b in (a, [1+1e-12, 2, 3-1e-12]):
            answer = self.fit([a, b], [1, 0, -1])
            self.assertEqual(answer['reason'], 'training')

    def test_invalid_columns_and_search_bounds_are_checked_before_a_match(self):
        a = [1, 2]
        for columns, targets, limit in (
            ([], a, 48), ([a]*13, a, 48), ([a, [1]], a, 48), ([a, [1, True]], a, 48),
            ([a, [1, 2**53]], a, 48), ([[1]], [1], 48), ([a], [1, 2**53], 48),
            ([a], a, 0), ([a], a, 65), ([a], a, False), ([[1]*9], [1]*9, 48),
        ):
            with self.subTest(columns=columns, targets=targets, limit=limit):
                with self.assertRaises(LanguageError) as err:
                    self.fit(columns, targets, limit)
                self.assertNotIsInstance(err.exception, ResourceLimit)

    def test_unrepresentable_weights_do_not_mask_a_later_valid_source(self):
        # The first exact ratio is beyond the finite range. Treat it like
        # any other out-of-bounds coefficient and continue the search.
        later = self.fit([[1e-320, 1e-320], [1, 1]], [1, 1])
        self.assertEqual((later['indices'], later['weights']), ([1], [1]))
        pair = self.fit([[0, 1e-320, 0], [1, 0, 1], [0, 1, 0]], [1, 1, 1])
        self.assertEqual((pair['indices'], pair['weights']), ([1, 2], [1, 1]))
