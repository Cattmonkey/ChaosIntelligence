"""Black-box checks for choosing, reviewing and deferring sensor tasks."""

from copy import deepcopy
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_consolidation import PROBES, REVIEW
from tests.test_plasticity import AXES, IMPORT as PLASTICITY, bank, route, task


IMPORT = 'import "std/curriculum" as U; '
STEP = '''
    var calls = [];
    fn examine(name) { calls=append(calls,name); input.tests[name] }
    let r = await U.step(input.state,input.rows,examine,input.probes,input.review,
                         budget=input.budget,rate=input.rate);
    [r,calls]
'''


def observations(slopes, points=AXES):
    return [
        dict(x=[x, y], signals={k: a * x + b * y for k, (a, b) in slopes.items()}) for x, y in points
    ]


def holdouts(**slopes):
    return {k: task(a, b)['holdout'] for k, (a, b) in slopes.items()}


class CurriculumTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.initialize = ProgramBundle(IMPORT + 'U.create(input)')
        cls.planner = ProgramBundle(IMPORT + 'U.plan(input.state,input.rows,budget=input.budget)')
        cls.step = ProgramBundle(IMPORT + STEP)
        cls.async_step = ProgramBundle(IMPORT + STEP.replace('fn examine', 'async fn examine'))

    def create(self, value):
        result = Evaluator().run(self.initialize, {'input': value})
        self.assertEqual(result, dict(schema=1, turn=0, bank=value, history=[]))
        return result

    def plan(self, state, rows, budget=4):
        args = dict(state=state, rows=rows, budget=budget)
        return Evaluator().run(self.planner, {'input': args})

    def advance(
        self,
        state,
        rows,
        tests=None,
        *,
        budget=4,
        rate=0.5,
        probes=PROBES,
        review=REVIEW,
        asynchronous=False
    ):
        before = deepcopy(state)
        args = dict(
            state=state,
            rows=rows,
            tests=tests or {},
            budget=budget,
            rate=rate,
            probes=probes,
            review=review,
        )
        source = self.async_step if asynchronous else self.step
        result, calls = Evaluator().run(source, {'input': args})
        self.assertEqual(calls, [result['name']] if result['action'] == 'learn' else [])
        self.assertEqual(before, state)
        if result['action'] == 'retain':
            self.assertEqual((result['state'], result['accepted'], result['updates']), (state, False, 0))
        else:
            self.assertEqual(result['state']['turn'], state['turn'] + 1)
            if not result['accepted']:
                self.assertEqual(result['state']['bank'], state['bank'])
        return result

    def invalid(self, function, *args, **kwargs):
        with self.assertRaises(LanguageError) as e:
            function(*args, **kwargs)
        self.assertNotIsInstance(e.exception, ResourceLimit)

    def test_survey_shares_each_module_batch_across_all_observed_channels(self):
        base = bank((1, 0), (0, 1))
        base.update(
            generation=4, routes=dict(x=route(0), y=route(1), blend=route(0, 1), diff=route(0, 1, -1))
        )
        rows = observations(dict(x=(1, 0), y=(0, 1), blend=(1, 1), diff=(1, -1), new=(1, 2)))
        calls = []

        def observe(node, env, frames):
            if node[0] == 'block' and frames and frames[-1]['name'] == 'batch' and 'model' in env.values:
                calls.append((env.values['model'], env.values['inputs']))

        src = PLASTICITY + 'P.survey(input.bank,input.rows)'
        report = Evaluator(debug_hook=observe).run(src, {'input': dict(bank=base, rows=rows)})
        self.assertEqual(report, dict(gaps={'new': 0.5}, drift=[]))
        self.assertEqual(calls, [(m, list(map(list, AXES))) for m in base['modules']])

    def test_minimum_mean_gap_uses_one_existing_route_for_the_whole_window(self):
        base = bank((4, 0), (0, 4))
        base.update(generation=3, routes=dict(x=route(0), y=route(1), diff=route(0, 1, -1)))
        state = self.create(base)
        candidates = {'switch': (4, 4), 'near': (4, -3.75), 'weak': (0.5, 0), 'diff': (4, -4)}
        rows = observations(candidates)
        # "switch" matches X on horizontal samples and Y on vertical
        # samples. Selecting a different expert per sample would give zero.
        expected = {}
        for name in ('switch', 'near', 'weak'):
            expected[name] = min(
                sum(abs(r['signals'][name] - a * x - b * y) for r, (x, y) in zip(rows, AXES))
                for a, b in [(0, 0), (4, 0), (0, 4), (4, -4)]
            ) / len(rows)
        self.assertEqual(expected, dict(switch=2, near=0.125, weak=0.25))
        decision = self.plan(state, rows)
        self.assertEqual(decision['gaps'], expected)
        self.assertEqual(
            (decision['action'], decision['name'], decision['gap']), ('learn', 'near', 0.125)
        )

    def test_ties_ignore_record_order_and_names_are_data(self):
        state = self.create(bank())
        key = 'a"); throw "ignored"'
        rows = observations({'z': (1, 0), key: (0, 1)})
        for i in (0, 2):
            rows[i]['signals'] = dict(reversed(list(rows[i]['signals'].items())))
        self.assertEqual(self.plan(state, rows), self.plan(state, rows[::-1]))
        self.assertEqual(self.plan(state, rows)['name'], key)
        result = self.advance(state, rows, {key: task(0, 1)['holdout']})
        self.assertEqual(result['state']['bank']['routes'], {key: route(0)})

    def test_examine_only_the_selected_name_and_do_not_retry_rejected_target(self):
        state = self.create(bank())
        rows = observations(dict(z=(1, 0), a=(0, 1)))
        success = self.advance(state, rows, holdouts(a=(0, 1)), asynchronous=True)
        rejection = self.advance(state, rows, holdouts(a=(1, 0)))
        for key in ('name', 'action', 'gap', 'gaps', 'operation', 'updates'):
            self.assertEqual(success[key], rejection[key])
        self.assertEqual((success['reason'], rejection['reason']), ('accepted', 'holdout'))
        self.assertEqual(
            rejection['state']['history'], [dict(name='a', generation=0, budget=4, reason='holdout')]
        )
        following = self.advance(rejection['state'], rows, holdouts(z=(1, 0)))
        self.assertEqual((following['name'], following['accepted']), ('z', True))
        self.assertEqual(following['skipped'], dict(a='holdout'))
        self.assertEqual(self.advance(following['state'], rows)['reason'], 'blocked')

    def test_training_failures_age_out_only_after_nine_real_attempts(self):
        state = self.create(bank())
        for i in range(10):
            name = 'issue' + str(i)
            # No bias or linear weights can fit both +1 and -1 to +1
            # and simultaneously return 0 on both vertical observations.
            rows = [dict(x=[x, y], signals={name: x * x}) for x, y in AXES]
            if i == 0:
                original = rows
            result = self.advance(state, rows, {name: task(1, 0)['holdout']})
            self.assertEqual((result['reason'], result['updates']), ('training', 4))
            state = result['state']
            if i in (0, 8):
                self.assertEqual(self.advance(state, original)['reason'], 'blocked')
        self.assertEqual([h['name'] for h in state['history']], ['issue' + str(i) for i in range(1, 10)])
        self.assertEqual(self.plan(state, original)['name'], 'issue0')

    def test_zero_budget_allows_reuse_and_a_larger_budget_reopens_a_deferred_lesson(self):
        state = self.create(bank((1, 0)))
        rows = observations(dict(y=(0, 1)))
        result = self.advance(state, rows, holdouts(y=(0, 1)), budget=3)
        self.assertEqual((result['reason'], result['updates']), ('budget', 0))
        for budget in (0, 3):
            self.assertEqual(self.advance(result['state'], rows, budget=budget)['reason'], 'blocked')
        retry = self.advance(result['state'], rows, holdouts(y=(0, 1)), budget=4)
        self.assertEqual((retry['operation'], retry['updates']), ('grow', 4))
        reuse = self.advance(state, observations(dict(copy=(1, 0))), holdouts(copy=(1, 0)), budget=0)
        self.assertEqual((reuse['operation'], reuse['updates'], reuse['accepted']), ('reuse', 0, True))

    def test_drift_stops_all_learning_and_exact_observations_are_terminal(self):
        state = self.create(bank((1, 0)))
        rows = observations({'0': (1.0, 0.0)})
        self.assertEqual(self.advance(state, rows)['reason'], 'mastered')
        for r in rows:
            r['signals']['new'] = 0
        rows[-1]['signals']['0'] += 0.00001
        r = self.advance(state, rows)
        self.assertEqual((r['reason'], r['drift']), ('drift', ['0']))

    def test_survey_blocks_inexact_large_operand_comparisons(self):
        # Float subtraction alone would lose this unit difference, either
        # falsely confirming mastery or falsely assigning a zero-cost gap.
        state = self.create(bank((1.0, 0.0)))
        for name in ('0', 'large'):
            rows = observations({name: (1, 0)}, [(2**53 + 1, 0), (0, 1)])
            self.invalid(self.plan, state, rows)
        huge = self.create(bank((2**53 + 1, 0)))
        self.invalid(self.plan, huge, observations(dict(small=(1, 0))))
        rows = observations(dict(small=(1, 0)))
        rows[0]['signals']['small'] = -(2**53 + 1)
        self.invalid(self.plan, state, rows)
        largest = 2**53 - 1
        safe = observations({'0': (1, 0)}, [(largest, 0), (-largest, 0)])
        self.assertEqual(self.plan(state, safe)['reason'], 'mastered')

    def test_unsafe_integer_target_cannot_be_mistaken_for_an_exact_reuse(self):
        source = ProgramBundle(PLASTICITY + 'await P.learn(input.bank,input.task,budget=0)')
        known = bank((1.0, 0.0))
        unsafe = 2**53 + 1
        # A floating-point prediction can round to an adjacent integer.
        # Do not admit it as an exact match in training or in held-out data.
        for job, reason in [(task(1, 0, train=[(unsafe, 0), (0, 1)]), 'budget'),
                            (task(1, 0, holdout=[(-unsafe, 0)]), 'holdout')]:
            args = dict(bank=known, task=job)
            result = Evaluator().run(source, {'input': args})
            self.assertEqual((result['accepted'], result['reason']), (False, reason))
            # Integer-only tasks retain the full precision of the old API.
            args['bank'] = bank((1, 0))
            self.assertTrue(Evaluator().run(source, {'input': args})['accepted'])
        safe = task(1, 0, train=[(2**53 - 1, 0), (0, 1)])
        result = Evaluator().run(source, {'input': dict(bank=known, task=safe)})
        self.assertEqual((result['accepted'], result['operation']), (True, 'reuse'))

    def test_capacity_pressure_rewires_once_then_reopens_the_blocked_name(self):
        full = bank((1, -1), (1, 0), (0, 1))
        full['routes'] = dict(diff=route(0), x=route(1), blend=route(1, 2))
        state = self.create(full)
        rows = observations(dict(heavy=(1, 2)))
        tests = holdouts(heavy=(1, 2))
        pressure = self.advance(state, rows, tests)
        self.assertEqual((pressure['reason'], pressure['updates']), ('capacity', 0))
        # The old target must still be present to justify any rewiring.
        self.assertEqual(
            self.advance(pressure['state'], observations(dict(x=(1, 0))))['reason'], 'mastered'
        )
        result = self.advance(pressure['state'], rows)
        self.assertEqual(
            (result['action'], result['reason'], result['released']), ('compact', 'compacted', 1)
        )
        self.assertEqual(result['state']['bank']['modules'], full['modules'][1:])
        retry = self.advance(result['state'], rows, tests)
        self.assertEqual(
            (retry['name'], retry['accepted'], retry['operation']), ('heavy', True, 'residual')
        )
        self.assertEqual(retry['state']['bank']['generation'], 4)
        # A full observation window can independently veto a bad proposal.
        # Only a uniformly blind window needs the geometry check.
        blind = observations(dict(heavy=(1, 2)),[(1,0),(-1,0)])
        for window, review, reason in [(rows, REVIEW, 'review'), (rows, [[4,0]], 'review'),
                                       (blind, [[4,0]], 'coverage')]:
            blocked = self.advance(pressure['state'], window, probes=[[3, 0], [-3, 0]], review=review)
            self.assertEqual((blocked['reason'], blocked['released']), (reason, 0))
            self.assertEqual(self.advance(blocked['state'], rows)['reason'], 'blocked')

    def test_irreducible_bank_still_supports_a_different_composable_goal(self):
        state = self.create(bank((1, 0), (0, 1), capacity=2))
        rows = observations(dict(heavy=(1, 2)))
        pressure = self.advance(state, rows, holdouts(heavy=(1, 2)))
        failed = self.advance(pressure['state'], rows)
        self.assertEqual(failed['reason'], 'unchanged')
        other = observations(dict(heavy=(1, 2), far=(5, 7)))
        extra = self.advance(failed['state'], other, holdouts(far=(5, 7)))
        self.assertEqual((extra['name'], extra['reason']), ('far', 'capacity'))
        self.assertEqual(self.advance(extra['state'], other)['reason'], 'blocked')
        cheap = observations(dict(heavy=(1, 2), sum=(1, 1)))
        result = self.advance(extra['state'], cheap, holdouts(sum=(1, 1)), budget=0)
        self.assertEqual(
            (result['operation'], result['accepted'], result['updates']), ('compose', True, 0)
        )

    def test_current_window_can_veto_a_non_linear_merge(self):
        def network(a):
            return [dict(weights=[[a]], bias=[0], activation='relu')]
        prior = dict(bank((0,0),(0,0),capacity=2),seed=network(0),
                     modules=[network(-1),network(-2)],routes=dict(a=route(0),b=route(1)))
        # The independent positive inputs cannot distinguish the two ReLUs.
        # Both old tasks are checked on this window even if neither is shown.
        rows = [dict(x=[x],signals=dict(extra=-4*x)) for x in (-1,-2)]
        options = dict(probes=[[1],[2]],review=[[3]])
        first = self.advance(self.create(prior),rows,dict(extra=[dict(x=[-3],y=12)]),**options)
        self.assertEqual(first['reason'],'capacity')
        result = self.advance(first['state'],rows,**options)
        self.assertEqual((result['reason'],result['released'],result['failed']),('review',0,['b']))
        self.assertEqual(result['state']['bank'],prior)
        self.assertEqual(self.advance(result['state'],rows,**options)['reason'],'blocked')

    def test_full_window_stops_after_all_eight_capacity_failures(self):
        state = self.create(bank((1,0),capacity=1))
        slopes = {str(i):(i,0) for i in range(2,10)}
        rows = observations(slopes,[(1,0),(-1,0)])
        tests = holdouts(**slopes)
        outcomes = []
        for i in range(10):
            r = self.advance(state,rows,tests)
            state = r['state']
            outcomes.append(r['reason'])
        self.assertEqual(outcomes,['capacity','unchanged']+['capacity']*7+['blocked'])
        self.assertEqual((state['turn'],len(state['history'])),(9,9))

    def test_task_limit_is_independent_of_free_modules(self):
        full = dict(bank((1, 0)), generation=8, routes={str(i): route(0) for i in range(8)})
        state = self.create(full)
        result = self.advance(state, observations(dict(extra=(1, 0))))
        self.assertEqual(result['reason'], 'limit')

    def test_last_representable_turn_is_a_readable_terminal_checkpoint(self):
        max_turn = 2**53 - 1
        history = [
            dict(name='old' + str(i), generation=0, budget=4, reason='training') for i in range(9)
        ]
        initial = dict(self.create(bank()), turn=max_turn - 1, history=history)
        result = self.advance(initial, observations(dict(x=(1, 0))), holdouts(x=(1, 0)))
        final = result['state']
        self.assertEqual(final['turn'], max_turn)
        rows = observations(dict(y=(0, 1)))
        self.assertEqual(self.advance(final, rows)['reason'], 'limit')
        self.invalid(self.plan, dict(final, turn=max_turn + 1), rows)

    def test_invalid_bank_or_history_cannot_direct_selection(self):
        state = self.create(bank())
        rows = observations(dict(x=(1, 0)))
        self.invalid(self.create, dict(bank(), generation=1))
        for bad in (
            dict(state, extra=True),
            dict(state, turn=-1),
            dict(state, schema=True),
            dict(state, turn=2),
            dict(state, bank=dict(bank(), modules=[[]])),
            dict(state, turn=1, history=[None]),
        ):
            self.invalid(self.plan, bad, rows)
        event = dict(name='x', generation=0, budget=4, reason='holdout')
        for bad in (
            dict(event, name=' '),
            dict(event, budget=9),
            dict(event, generation=1),
            dict(event, extra=3),
            dict(event, reason='made-up'),
            dict(event, generation=False),
        ):
            self.invalid(self.plan, dict(state, turn=1, history=[bad]), rows)

    def test_bounds_distinct_inputs_and_consistent_signal_sets(self):
        state = self.create(bank())
        slopes = {str(i): (i, 0) for i in range(8)}
        rows = observations(slopes, [(x, 0) for x in range(8)])
        self.assertEqual(self.plan(state, rows)['name'], '0')
        bad = [
            [],
            rows[:1],
            rows + [dict(rows[0], x=[8, 0])],
            observations(dict(slopes, extra=(0, 0))),
            observations({' ': (1, 0)}),
            observations({'a' * 65: (1, 0)}),
            observations({}),
        ]
        for edit in (
            dict(extra=0),
            dict(x=[1.0, -0.0]),
            dict(x=[0]),
            dict(x=[True, 2]),
            dict(signals={'0': 1}),
            dict(signals=dict(rows[0]['signals'], **{'2': False})),
        ):
            bad.append([dict(rows[0], **edit), rows[1]])
        for window in bad:
            with self.subTest(window=window):
                self.invalid(self.plan, state, window)
        small = observations(dict(x=(1, 0)))
        for budget in (-1, 9, True):
            self.invalid(self.plan, state, small, budget=budget)
        self.invalid(self.advance, state, small, holdouts(x=(1, 0)), rate=0)
        for tests in ([], [dict(x=[1.0, -0.0], y=1)], [dict(x=[2, 1], y=False)]):
            self.invalid(self.advance, state, small, dict(x=tests))
