"""Equal-budget retention experiment, checked against independent scalar SGD."""
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source


SOURCE = (Path(__file__).resolve().parents[1] / 'examples/feedback/retention.chaos').read_text()


def held_out_errors(sequence, initial=0.5, magnitude=0.75):
    # For constant action +1, the action weight and hidden bias have equal
    # gradients. Fold them into one offset, updating it with twice the gradient.
    slope, offset, readout, bias = initial, 1, 0, 0
    for x in sequence:
        hidden = max(0, slope * x + offset)
        step = 0.25 * (x - (readout * hidden + bias))
        if hidden > 0:
            slope += step * readout * x
            offset += 2 * step * readout
        readout += step * hidden
        bias += step
    return [abs(readout * max(0, slope * x + offset) + bias - target)
            for x, target in ((magnitude, 1), (-magnitude, -1))]


class RetentionExperiment(unittest.TestCase):
    def test_equal_update_budget_and_held_out_errors(self):
        ev = Evaluator()
        result = ev.run(SOURCE, {'input':None})
        self.assertLess(ev.steps, 30000)
        for name, sequence in (('afterA', [1]), ('recentOnly', [1, -1, -1]), ('withReplay', [1, -1, 1])):
            row = result[name]
            old, new = held_out_errors(sequence)
            self.assertEqual(row['steps'], len(sequence))
            self.assertAlmostEqual(row['oldError'], old)
            self.assertAlmostEqual(row['newError'], new)
            self.assertAlmostEqual(row['meanError'], (old + new) / 2)
            self.assertAlmostEqual(row['newHeavyError'], (old + 4 * new) / 5)
        for name in ('recentOnly', 'withReplay'):
            self.assertAlmostEqual(result['forgetting'][name],
                                   result[name]['oldError'] - result['afterA']['oldError'])
        recent, replay = result['recentOnly'], result['withReplay']
        self.assertLess(result['forgetting']['withReplay'], result['forgetting']['recentOnly'])
        self.assertAlmostEqual(result['newTaskCost'], replay['newError'] - recent['newError'])
        self.assertGreater(result['newTaskCost'], 0)
        self.assertLess(replay['meanError'], recent['meanError'])
        self.assertGreater(replay['newHeavyError'], recent['newHeavyError'])

    def test_fixed_sweep_includes_counterexamples_and_a_fresh_b_baseline(self):
        from examples.feedback.retention_study import sweep, report as render

        report = sweep()
        self.assertEqual(report['runs'], 8)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'results.html'
            self.assertEqual(render(report, out)['kind'], 'report')
            body = out.read_text(encoding='utf-8')
            self.assertIn('逐组比较', body)
            self.assertIn('6 / 8', body)
            self.assertIn('0.629', body)
            self.assertIn('1.228', body)
            self.assertIn("connect-src", body)
        self.assertEqual([r['slope'] for r in report['rows']],
                         [-1, -0.75, -0.5, -0.25, 0.25, 0.5, 0.75, 1])
        self.assertEqual(report['replayWins'],
                         dict(oldError=8, newError=1, meanError=6, newHeavyError=1))
        for name, sequence in (('afterA', [1]), ('recentOnly', [1, -1, -1]),
                               ('withReplay', [1, -1, 1]), ('onlyB', [-1, -1])):
            old_errors, new_errors = [], []
            for row in report['rows']:
                self.assertEqual(row['grid'], [0.25, 0.5, 0.75])
                self.assertEqual(row[name]['steps'], len(sequence))
                errors = [held_out_errors(sequence, row['slope'], x) for x in row['grid']]
                old, new = [sum(vals) / len(vals) for vals in zip(*errors)]
                self.assertAlmostEqual(row[name]['oldError'], old)
                self.assertAlmostEqual(row[name]['newError'], new)
                old_errors.append(old)
                new_errors.append(new)
            self.assertAlmostEqual(report['averages'][name]['oldError'], sum(old_errors) / 8)
            self.assertAlmostEqual(report['averages'][name]['newError'], sum(new_errors) / 8)

    def test_source_and_executable_report_the_same_tradeoff(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        program = load_executable(compile_executable(SOURCE))
        self.assertEqual(Evaluator().run(program, {'input':None}), Evaluator().run(format_source(SOURCE), {'input':None}))


if __name__ == '__main__':
    unittest.main()
