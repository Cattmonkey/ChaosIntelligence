"""Check the world-model sweep against an independent two-step simulator."""
import json
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.world_study import SOURCE, report, sweep


class WorldStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = sweep()

    def test_policy_actions_and_final_positions(self):
        rows = self.results['rows']
        self.assertEqual([r['gain'] for r in rows], [-1,0,0.25,0.5,0.75,1,1.25,1.5,2,2.5])
        for row in rows:
            g = row['gain']
            with self.subTest(gain=g):
                self.assertEqual((row['firstAction'], row['observed']), (1, g))
                self.assertEqual(row['predictionError'], abs(g - 1))
                # The model assumes unit gain. Only the simulator uses g.
                action = min((1, 0, -1), key=lambda u: abs(g + u - 2))
                stop = abs(g - 1) > 0.5
                self.assertEqual(row['gateStatus'], 'drift' if stop else 'ready')
                for policy, u in [('openLoop', 1), ('replan', action),
                                  ('gated', None if stop else action)]:
                    x = g if u is None else g + g * u
                    self.assertEqual(row[policy], dict(secondAction=u, finalState=x,
                                                       finalError=abs(x - 2), overshoot=x > 2))

    def test_refused_runs_remain_in_denominator(self):
        self.assertEqual(self.results['runs'], 10)
        self.assertEqual(self.results['summary'], {
            'openLoop': dict(meanError=1.55, overshoots=4, refusals=0),
            'replan': dict(meanError=1.1, overshoots=3, refusals=0),
            'gated': dict(meanError=1.025, overshoots=3, refusals=5),
        })
        self.assertEqual(self.results['refusalEffect'], dict(better=1, tied=3, worse=1))

    def test_report_round_trips_json_and_keeps_refusals_distinct_from_zero(self):
        data = json.loads(json.dumps(self.results, allow_nan=False))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'results.html'
            self.assertEqual(report(data, out)['kind'], 'report')
            body = out.read_text(encoding='utf-8')
            for label in ('connect-src', '停步的影响', '动作与终点', '1.025', '1.75', 'data-null'):
                self.assertIn(label, body)
            with self.assertRaises(FileExistsError):
                report(data, out)

    def test_source_and_executable_agree_on_costly_refusal(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        expected = next(r for r in self.results['rows'] if r['gain'] == 0.25)
        for source in (format_source(SOURCE), load_executable(compile_executable(SOURCE))):
            self.assertEqual(Evaluator().run(source, {'input': None}), expected)


if __name__ == '__main__':
    unittest.main()
