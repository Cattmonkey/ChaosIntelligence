"""Autonomous goals may use two learned functions without a target channel."""

from copy import deepcopy
import json
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import Native, ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_growth import AUDIT, IMPORT, energy, samples, window


PROBES = [[2, -1], [1, 3], [-1, 2], [0.5, -3], [4, 2]]
PARENTS = ['horizontal', 'vertical']
EXPLORE = """
    fn check(goal) { exam(goal) }
    await G.explore(input.state,input.probes,check)
"""


def target(x, y):
    return (x * x + y * y) ** 2


def holdout():
    return [dict(x=[a, b], y=target(a, b)) for a, b in [(-5, 1), (3, -4)]]


class GrowthProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.preview = ProgramBundle(IMPORT + 'G.propose(input.state,input.probes)')
        cls.explore = ProgramBundle(IMPORT + EXPLORE)
        cls.async_explore = ProgramBundle(IMPORT + EXPLORE.replace('fn check', 'async fn check'))
        cls.initial = Evaluator().run(IMPORT + 'G.create(2)')
        lesson = ProgramBundle(
            IMPORT
            + """
            fn examine(name) { input.tests }
            await G.step(input.state,input.rows,examine)
        """
        )
        state = cls.initial
        for name, fn in zip(PARENTS, [energy, lambda x, y: y * y]):
            args = dict(state=state, rows=window(**{name: fn}), tests=samples(fn))
            r = Evaluator().run(lesson, {'input': args})
            if not r['accepted']:
                raise AssertionError(r['reason'])
            state = r['state']
        cls.trained = state

    def propose(self, state, probes=PROBES):
        return Evaluator().run(self.preview, {'input': dict(state=state, probes=probes)})

    def trial(self, state, tests, probes=PROBES, *, asynchronous=False):
        self.requests = []

        def examine(goal):
            self.requests.append(deepcopy(goal))
            return tests

        e = Evaluator()
        program = self.async_explore if asynchronous else self.explore
        args = dict(state=state, probes=probes)
        before = deepcopy(args)
        try:
            r = e.run(program, dict(input=args, exam=Native('exam', examine, e)))
        finally:
            self.assertEqual(args, before)
        self.assertEqual(r['accepted'], r['reason'] == 'accepted')
        self.assertEqual(
            self.requests, [r['goal']] if r['reason'] in ('accepted', 'holdout', 'declined') else []
        )
        if not r['accepted']:
            self.assertEqual(r['state']['nodes'], state['nodes'])
        return r

    def test_propose_uses_only_unlabeled_inputs_and_learned_parents(self):
        goal = self.propose(self.trained)
        self.assertEqual(goal, self.propose(json.loads(json.dumps(self.trained))))
        self.assertNotIn(goal['name'], PARENTS)
        self.assertEqual(goal['parents'], PARENTS)
        self.assertEqual(goal['sources'], [[*PARENTS, 1]])
        self.assertEqual((goal['activation'], goal['weights']), ('square', [1]))
        result = self.trial(self.trained, holdout(), asynchronous=True)
        self.assertEqual((result['reason'], result['goal'], result['name']), ('accepted', goal, goal['name']))
        state = json.loads(json.dumps(result['state'], allow_nan=False))
        self.assertEqual(state['nodes'][:-1], self.trained['nodes'])
        new = state['nodes'][-1]
        for key in ('name', 'parents', 'activation', 'sources', 'weights'):
            self.assertEqual(new[key], goal[key])
        # Independently exercise the persisted function with unseen evaluation points.
        src = IMPORT + 'map(G.compile(input.state,input.name),input.points)'
        args = dict(state=state, name=goal['name'], points=list(map(list, AUDIT)))
        self.assertEqual(Evaluator().run(src, {'input': args}), [target(x, y) for x, y in AUDIT])

    def test_decline_and_holdout_veto_move_on_without_another_exam(self):
        bad = holdout()
        bad[-1]['y'] += 1
        goal = self.propose(self.trained)
        for tests, reason in [([], 'declined'), (bad, 'holdout')]:
            with self.subTest(reason=reason):
                r = self.trial(self.trained, tests)
                self.assertEqual((r['reason'], r['goal']), (reason, goal))
                next_goal = self.propose(r['state'])
                self.assertIsNotNone(next_goal)
                self.assertTrue(any(next_goal[k] != goal[k] for k in ('activation', 'sources', 'weights')))
                self.assertEqual(self.trial(r['state'], [])['goal'], next_goal)

    def test_absent_parents_or_full_bank_skip_the_exam(self):
        self.assertIsNone(self.propose(self.initial))
        self.assertEqual(self.trial(self.initial, [])['reason'], 'quiet')
        full = dict(self.trained, capacity=2)
        self.assertEqual(self.trial(full, [])['reason'], 'capacity')

    def test_no_distinct_output_skips_the_exam(self):
        # Each parent is constant over these distinct inputs, so every
        # candidate in this frontier has a constant response as well.
        probes = [[2, 3], [-2, 3], [2, -3], [-2, -3]]
        self.assertIsNone(self.propose(self.trained, probes))
        r = self.trial(self.trained, [], probes)
        self.assertEqual((r['reason'], r['goal']), ('duplicate', None))

    def test_observed_utility_changes_the_first_pair(self):
        # The third function has a good outcome on an independent use case.
        # This should influence selection even before the first proposal.
        src = (
            IMPORT
            + """
            fn examine(name) { input.tests }
            let learned = await G.step(input.state,input.rows,examine);
            let r = G.assess(learned.state,{name:"sum",x:[5,-1],y:4});
            [learned.state,r.state]
        """
        )

        def total(x, y):
            return x + y

        args = dict(state=self.trained, rows=window(sum=total), tests=samples(total))
        prior, current = Evaluator().run(src, {'input': args})
        self.assertEqual(self.propose(prior)['parents'], PARENTS)
        self.assertIn('sum', self.propose(current)['parents'])

    def test_bad_probes_fail_before_exam_and_holdout_must_be_fresh(self):
        for probes in (
            PROBES[:2],
            PROBES + [[4, 3], [5, 1]],
            PROBES + [[2.0, -1.0]],
            PROBES + [[1]],
            PROBES + [[True, 1]],
            window(energy=energy),
        ):
            with self.subTest(probes=probes), self.assertRaises(LanguageError) as error:
                self.trial(self.trained, [], probes)
            self.assertNotIsInstance(error.exception, ResourceLimit)
            self.assertFalse(self.requests)

        for tests in (
            [dict(x=[2.0, -1], y=25)],
            holdout() * 2,
            [dict(x=[1], y=0)],
            [dict(x=[-5, 1], y=True)],
            [dict(x=[k, 6], y=0) for k in range(7)],
        ):
            with self.subTest(tests=tests), self.assertRaises(LanguageError) as error:
                self.trial(self.trained, tests)
            self.assertNotIsInstance(error.exception, ResourceLimit)
            self.assertEqual(self.requests, [self.propose(self.trained)])
