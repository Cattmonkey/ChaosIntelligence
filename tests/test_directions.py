"""Cold-start signed projections and replay at the plasticity boundary."""
import unittest

from chaos import Evaluator, LanguageError
from chaos.language import ResourceLimit
from chaos.modules import ProgramBundle
from tests.test_plasticity import IMPORT, bank
from tests.test_structure import NAME, POINTS, product, samples, window


PROPOSE = IMPORT + '''
    let report = P.prepare(input.bank).survey(input.rows);
    let c = report.construct(input.name,input.axes,input.limit,input.extra);
'''


class DirectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_trial = ProgramBundle(PROPOSE + '''
            if c.reason == "candidate" { c.review(input.tests) } else { c }
        ''')

    def trial(self, **changes):
        args = dict(bank=bank(capacity=1), rows=window(), name=NAME, axes=[0, 1],
                    limit=8, extra=[], tests=samples(product))
        args.update(changes)
        return Evaluator().run(self.run_trial, {'input': args})

    def reject(self, **changes):
        with self.subTest(changes=changes), self.assertRaises(LanguageError) as error:
            self.trial(**changes)
        self.assertNotIsInstance(error.exception, ResourceLimit)

    def test_construct_without_priors_and_deploy_on_unseen_input(self):
        prior = dict(bank(capacity=1), seed=[dict(weights=[[0]*4], bias=[0], activation='linear')])
        rows = [dict(x=[3, x, 4, y], signals={NAME: -2*x*y}) for x, y in POINTS]
        result = self.trial(bank=prior, rows=rows, axes=[1, 3], tests=[dict(x=[0, -3, 0, 1], y=6)])
        self.assertEqual((result['reason'], result['tried']), ('accepted', 8))
        self.assertEqual(result['architecture'], dict(
            activation='square', weights=[-.5, .5],
            sources=[dict(pair=[1, 3], sign=s) for s in (1, -1)]))
        self.assertEqual(result['state']['modules'][0][0]['weights'], [[0, 1, 0, 1], [0, 1, 0, -1]])
        src = IMPORT + 'P.compile(input.bank,input.name)([9,5,-1,4])'
        self.assertEqual(Evaluator().run(src, {'input': dict(bank=result['state'], name=NAME)}), -40)

    def test_earlier_observations_only_veto_and_never_become_exam_rows(self):
        extra = samples(product, [(0, 0), (2, 3), (-3, 2)])
        rows = window(points=POINTS+[(2, 1), (1, -2)])
        self.assertEqual(self.trial(rows=rows, extra=extra)['reason'], 'accepted')
        self.reject(rows=rows, extra=extra, tests=[dict(x=[-0.0, 0.0], y=0)])
        extra[2]['y'] = 0
        r = self.trial(rows=rows, extra=extra, tests=[])
        self.assertEqual((r['reason'], r['tried'], r['state']), ('training', 8, bank(capacity=1)))
        # Nonzero extra observations cannot rescue an uninformative training window.
        self.assertEqual(self.trial(rows=window(points=[(1, 0), (0, 1)]), extra=extra)['tried'], 0)

    def test_fresh_survey_keeps_seed_without_reusing_prior_routes(self):
        prior = bank((1, -1), capacity=1)
        src = IMPORT + '''
            let p = P.prepare(input.bank);
            let c = p.fresh(input.rows).construct(input.name,[0,1],8);
            let next = c.review(input.tests).state;
            [next,p.survey(input.rows).construct(input.name,[0,1],8).reason]
        '''
        args = dict(bank=prior, name=NAME, rows=window(), tests=samples(product))
        result, reason = Evaluator().run(src, {'input': args})
        self.assertEqual(reason, 'capacity')
        self.assertEqual(set(result['routes']), {NAME})
        self.assertEqual((result['seed'], result['capacity']), (prior['seed'], 1))

    def test_checked_replay_agrees_with_compiled_readout_for_each_activation(self):
        for activation, signal in [('linear', lambda x, y: 3*(x-y)),
                                   ('square', lambda x, y: (x+y)**2),
                                   ('relu', lambda x, y: -max(x-y, 0))]:
            with self.subTest(activation=activation):
                tests = samples(signal, [(1.25, -2), (-3, 4.0)])
                r = self.trial(rows=window(signal), tests=tests)
                self.assertEqual((r['reason'], r['architecture']['activation']), ('accepted', activation))
                src = IMPORT + 'map(P.compile(input.bank,input.name),input.points)'
                args = dict(bank=r['state'], name=NAME, points=[s['x'] for s in tests])
                self.assertEqual(Evaluator().run(src, {'input': args}), [s['y'] for s in tests])

    def test_guard_rejects_invalid_axes_budgets_names_and_replay_samples(self):
        for axes in [[], [0], [0, 1, 2], [-1, 0], [0, 0], [1, 0], [1, 2], [0, 1.0], [False, 1]]:
            self.reject(axes=axes)
        for limit in [0, 65, True]:
            self.reject(limit=limit)
        for extra in [samples(product, POINTS[:4]), [dict(x=[1.0, -0.0], y=0)], [dict(x=[2], y=2)],
                      [dict(x=[2, 3], y=2**53)], [dict(x=[2**53, 0], y=0)], [dict(x=[0, 0], y=True)],
                      [dict(x=[0, 0], y=0), dict(x=[0, 0.0], y=0)]]:
            self.reject(extra=extra)
        self.reject(name="absent")
        rows = window()
        for row in rows:
            row['signals']['0'] = 0
        self.reject(rows=rows, bank=bank((1, 0)))  # An old route drifted.
        self.reject(rows=rows, bank=bank((0, 0)), name="0")

    def test_caps_and_single_use_exam_guard(self):
        self.assertEqual(self.trial(limit=7, tests=[])['reason'], 'budget')
        self.assertEqual(self.trial(bank=bank((1, 0), capacity=1), tests=[])['reason'], 'capacity')
        source = IMPORT + '''
            let c = P.survey(input.bank,input.rows,guard=true).construct(input.name,[0,1],8);
            let first = try { c.review(input.first).reason } catch e { "invalid" };
            let second = try { c.review(input.good).reason } catch e { "blocked" };
            [first,second]
        '''
        for tests, expected in [([], 'invalid'), (samples(product), 'accepted'),
                                (samples(lambda x, y: 0), 'holdout')]:
            args = dict(bank=bank(), name=NAME, rows=window(), first=tests, good=samples(product))
            self.assertEqual(Evaluator().run(source, {'input': args}), [expected, 'blocked'])
