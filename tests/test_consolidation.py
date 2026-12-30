"""Structural and numerical contracts for discovery in std/plasticity."""
from copy import deepcopy
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_plasticity import IMPORT, bank, linear, route


PROBES = [[3, 0], [0, 3], [-2, 1]]
REVIEW = [[4, -2], [-1, -2]]


class ConsolidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = ProgramBundle(IMPORT + 'P.compact(input.state,input.probes,input.review)')
        cls.read = ProgramBundle(IMPORT + 'P.readout(input.state,keys(input.state.routes))(input.x)')

    def compact(self, state, probes=PROBES, review=REVIEW):
        args = dict(state=state, probes=probes, review=review)
        return Evaluator().run(self.program, {'input': args})

    def outputs(self, state, x):
        return Evaluator().run(self.read, {'input': dict(state=state, x=x)})['outputs']

    def reject(self, *args):
        with self.assertRaises(LanguageError) as raised:
            self.compact(*args)
        self.assertNotIsInstance(raised.exception, ResourceLimit)

    def test_global_cover_reindexes_both_signs_and_preserves_every_task(self):
        # Losing the difference and sum modules together is possible even
        # though both are in use. All eight tasks share just two signals.
        old = bank((1, -1), (1, 0), (0, 1), (1, 1), capacity=4)
        old['routes'].update(reverse=route(2, 1, -1), total=route(1, 2),
                             x=route(0, 2), y=route(1, 0, -1))
        old['generation'] = 8
        snapshot = deepcopy(old)
        result = self.compact(old)
        self.assertEqual(old, snapshot)
        self.assertEqual((result['accepted'], result['reason'], result['kept'], result['failed']),
                         (True, 'compacted', [1, 2], []))
        self.assertEqual((result['before'], result['after'], result['released'], result['reviewed']),
                         (4, 2, 2, 16))
        expected = dict(old, modules=[linear(1, 0), linear(0, 1)], routes={
            '0': route(0, 1, -1), '1': route(0), '2': route(1), '3': route(0, 1),
            'reverse': route(1, 0, -1), 'total': route(0, 1), 'x': route(0), 'y': route(1)})
        self.assertEqual(result['state'], expected)
        x, y = -5, 7
        self.assertEqual(self.outputs(result['state'], [x, y]), {
            '0': x-y, '1': x, '2': y, '3': x+y, 'reverse': y-x, 'total': x+y, 'x': x, 'y': y})
        again = self.compact(result['state'])
        self.assertEqual((again['reason'], again['state']), ('unchanged', expected))

    def test_rank_minimal_subsets_by_total_links_then_stable_mask(self):
        # Any two of X,Y,X+Y suffice. Repeated sums make dropping X+Y
        # more expensive. A further Y alias breaks the remaining tie.
        state = bank((1, 0), (0, 1), (1, 1))
        for alias, expected in [(None, [0, 1]), (2, [0, 2]), (1, [1, 2])]:
            with self.subTest(alias=alias):
                if alias is not None:
                    state['routes'][f'alias{alias}'] = route(alias)
                    state['generation'] += 1
                result = self.compact(state)
                self.assertEqual(result['kept'], expected)
                self.assertEqual(result['state']['routes'][str(expected[1])], route(1))

    def test_review_rejects_one_frozen_proposal_without_retry(self):
        state = bank((1, -1), (1, 0), (0, 1))
        state['routes'] = dict(diff=route(0), x=route(1), blend=route(1, 2))
        blind = [[3, 0], [-3, 0]]
        # All three tasks coincide on this axis. The first plan fails on
        # both off-axis points even though a valid two-module plan exists.
        blocked = self.compact(state, blind, [[2, 0]])
        no = self.compact(state, blind)
        self.assertEqual((blocked['accepted'], blocked['kept'], no['kept']), (False, [0], [0]))
        self.assertEqual((blocked['reason'], blocked['state'], blocked['failed'], blocked['released']),
                         ('coverage', state, [], 0))
        self.assertEqual((no['accepted'], no['reason'], no['state']), (False, 'review', state))
        self.assertCountEqual(no['failed'], ['x', 'blend'])
        self.assertEqual((no['before'], no['after'], no['released'], no['reviewed']), (3, 3, 0, 6))
        self.assertEqual(self.compact(state)['kept'], [1, 2])

    def test_shifted_plane_blocks_a_false_merge_even_with_full_linear_rank(self):
        # z and x+y+2 agree on the affine plane. Its position vectors span
        # three dimensions, while the differences span only two.
        def model(weights, bias):
            return [dict(weights=[weights], bias=[bias], activation='linear')]
        a, b = model([0, 0, 1], 0), model([1, 1, 0], 2)
        state = dict(bank((0, 0), (0, 0)), seed=a, modules=[a, b])
        probes = [[0, 0, 2], [0, 1, 3], [1, 0, 3]]
        review = [[1, 1, 4], [-2, 1, 1]]
        result = self.compact(state, probes, review)
        self.assertEqual((result['reason'], result['state'], result['reviewed']),
                         ('coverage', state, 4))
        # Opting out for a constrained domain must not bypass the review.
        relaxed = ProgramBundle(IMPORT + 'P.compact(input.state,input.probes,input.review,requireSpan=false)')
        for xs, expected in [(review, 'compacted'), ([[0, 0, 0]], 'review')]:
            args = dict(state=state, probes=probes, review=xs)
            self.assertEqual(Evaluator().run(relaxed, {'input': args})['reason'], expected)

    def test_badly_scaled_plane_cannot_manufacture_a_third_direction(self):
        # All points satisfy X - Y = Z. Elimination in fixed column order
        # amplifies rounding in the nearly parallel first two columns.
        def model(weights):
            return [dict(weights=[weights], bias=[0], activation='linear')]
        a, b = model([1, -1, 0]), model([0, 0, 1])
        state = dict(bank((0, 0), (0, 0)), seed=a, modules=[a, b])
        probes = [[0, 0, 0], [100000000, 99999999, 1]]
        review = [[33333333, 33333331, 2], [22222222, 22222219, 3]]
        result = self.compact(state, probes, review)
        self.assertEqual((result['reason'], result['state']), ('coverage', state))

    def test_joint_four_dimensional_span_with_permuted_pivots(self):
        model = [dict(weights=[[1, 0, 0, 0]], bias=[0], activation='linear')]
        state = dict(bank((0, 0), (0, 0)), seed=model, modules=[model, model])
        probes = [[0, 0, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0]]
        review = [[0, 1, 0, 0], [1, 0, 0, 0]]
        self.assertEqual(self.compact(state, probes, review[:1])['reason'], 'coverage')
        result = self.compact(state, probes, review)
        self.assertEqual((result['reason'], result['kept'], result['reviewed']),
                         ('compacted', [0], 4))

    def test_relative_pivot_guard_rejects_nearly_collinear_data(self):
        state = bank((1, 0), (1, 0))
        # Rescaling the entire second coordinate should not change the verdict.
        for scale in (1e-6, 1, 1e6):
            for offset, reason in [(1e-12, 'coverage'), (1e-6, 'compacted')]:
                with self.subTest(scale=scale, offset=offset):
                    result = self.compact(state, [[0, 0], [1, scale]], [[2, (2+offset)*scale]])
                    self.assertEqual(result['reason'], reason)

    def test_nonlinear_permuted_hidden_units_are_matched_by_behavior(self):
        def model(a, b):
            return [dict(weights=[a, b], bias=[0, 0], activation='softsign'),
                    dict(weights=[[1, 1]], bias=[1], activation='linear')]
        first = model([1, 0], [0, 1])
        second = model([0, 1], [1, 0])
        state = dict(bank((1, 0), (0, 1)), seed=first, modules=[first, second])
        result = self.compact(state)
        self.assertEqual(result['state'], dict(state, modules=[first], routes={'0': route(0), '1': route(0)}))
        self.assertEqual(self.outputs(result['state'], [-3, 1]), {'0': .75, '1': .75})

    def test_never_assume_tolerance_or_coerce_numeric_output_types(self):
        self.assertEqual(self.compact(bank((1, 0), (1 + 1e-14, 0)))['reason'], 'unchanged')
        state = bank((1, 0), (1.0, 0))
        self.assertEqual(self.compact(state)['reason'], 'unchanged')
        # Both probes produce Number. On integer review vectors the original
        # second task still returns Number but its proposed substitute gives Int.
        result = self.compact(state, [[3.0, 0], [-1.0, 1]])
        self.assertEqual((result['reason'], result['failed'], result['state']), ('review', ['1'], state))

    def test_no_shrink_and_no_illegal_double_use_of_one_module(self):
        double = bank((1, 0), (1, 0))
        double['routes']['1'] = route(0, 1)
        for state in [bank(), bank((0, 0)), bank((1, 0), (0, 1)), double]:
            with self.subTest(state=state):
                n = len(state['modules'])
                result = self.compact(state)
                self.assertEqual((result['state'], result['reason'], result['accepted']),
                                 (state, 'unchanged', False))
                self.assertEqual((result['kept'], result['released'], result['reviewed']),
                                 (list(range(n)), 0, 0))

    def test_input_bounds_distinct_coordinates_and_corrupt_states(self):
        state = bank((1, 0), (1, 0))
        probes = [[i, 0] for i in range(8)]
        review = [[0, i] for i in range(1, 7)]
        self.assertEqual(self.compact(state, probes, review)['reviewed'], 12)
        for xs, ys in [(probes[:1], review), (probes+[[8, 0]], review),
                       (probes, []), (probes, review+[[0, 7]]),
                       (PROBES+[[3.0, -0.0]], review), (probes, [[1.0, -0.0]]),
                       (probes, review+[[0, 1.0]]), (probes, [[1]]),
                       (PROBES+[[True, 1]], review), (probes, [['3', 0]]), (PROBES, [None])]:
            with self.subTest(xs=xs, ys=ys):
                # Even a bank too small for search must check the split.
                self.reject(bank(), xs, ys)
        for invalid in [dict(state, schema=2), dict(state, generation=1),
                        dict(state, routes={'0': route(0), '1': route(0)}),
                        dict(state, routes={'0': route(0), '1': route(1, 1)}),
                        dict(state, modules=[linear(1, 0), []])]:
            self.reject(invalid)
