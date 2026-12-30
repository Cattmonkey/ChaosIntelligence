"""Independent checks for the fixed-gain drift recovery experiment."""
import json
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.adapt_study import SOURCE, report, summarize, sweep


def recovery(y, radius):
    # Units of 1/16. Every endpoint and every change of slope in these
    # absolute losses (gain = 1 or 2) occurs on this integer lattice.
    if y - radius <= 0:
        return None
    gains = range(y - radius, y + radius + 1)

    def improvement(u):
        return min(abs(g - 32) - abs(g + g * u - 32) for g in gains)

    best = max((1, 0, -1), key=improvement)
    return best if improvement(best) > 0 else None


class AdaptStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = sweep()

    def test_entire_grid_against_integer_simulator(self):
        rows = self.results['rows']
        grid = [(g, n) for g in (-6, -1, 1, 3, 6, 10, 18, 22, 26, 34, 44) for n in (-2, 0, 2)]
        self.assertEqual([(r['gain'] * 16, r['noise'] * 16) for r in rows], grid)
        for row, (g, n) in zip(rows, grid):
            with self.subTest(gain=g / 16, noise=n / 16):
                y = g + n
                self.assertEqual((row['firstAction'], row['observed']), (1, y / 16))
                self.assertEqual(row['secondGain'], g / 16)
                self.assertEqual(row['predictionError'], abs(y - 16) / 16)
                drift = abs(y - 16) > 8
                plan = min((1, 0, -1), key=lambda u: abs(y + 16 * u - 32))
                for name, radius in [('gated', None), ('point', 0), ('bounded', 2)]:
                    u = plan
                    if drift:
                        u = None if radius is None else recovery(y, radius)
                    x = g if u is None else g + g * u
                    refusal = 'drift' if name == 'gated' else 'blocked'
                    self.assertEqual(row[name], dict(status=refusal if u is None else 'ready',
                                                     secondAction=u, finalState=x / 16,
                                                     finalError=abs(x - 32) / 16))

    def test_full_denominator_and_all_paired_comparisons(self):
        self.assertEqual(self.results['runs'], 33)
        self.assertEqual(self.results['summary'], {
            'gated': dict(meanError=623 / 528, refusals=22, zeroActions=0),
            'point': dict(meanError=601 / 528, refusals=14, zeroActions=0),
            'bounded': dict(meanError=604 / 528, refusals=17, zeroActions=0),
        })
        self.assertEqual(self.results['comparisons'], {
            'pointVsGated': dict(better=7, tied=25, worse=1),
            'boundedVsGated': dict(better=5, tied=28, worse=0),
            'boundedVsPoint': dict(better=1, tied=30, worse=2),
        })
        groups = self.results['groups']
        self.assertEqual([groups[g]['runs'] for g in ('reversed', 'slower', 'faster')], [6, 12, 15])
        self.assertEqual(groups['reversed']['comparisons']['pointVsGated']['worse'], 1)
        self.assertEqual(groups['slower']['comparisons']['boundedVsGated']['better'], 5)
        self.assertEqual(groups['faster']['comparisons']['boundedVsPoint']['tied'], 15)

    def test_zero_command_is_counted_separately_even_at_the_same_position(self):
        # The fixed grid never chooses zero. Exercise the counter explicitly.
        row = self.results['rows'][0]
        zero = dict(row['gated'], status='ready', secondAction=0)
        sample = dict(row, point=zero)
        stats = summarize([sample])
        self.assertEqual(stats['summary']['gated']['refusals'], 1)
        self.assertEqual(stats['summary']['point']['refusals'], 0)
        self.assertEqual(stats['summary']['point']['zeroActions'], 1)
        self.assertEqual(stats['comparisons']['pointVsGated']['tied'], 1)

    def test_changed_gain_hurts_both_recovery_policies(self):
        row = self.results['counterexample']
        self.assertEqual((row['gain'], row['noise'], row['secondGain']), (0.25, 0, -1))
        self.assertNotIn(row, self.results['rows'])
        self.assertEqual(row['gated']['finalError'], 1.75)
        self.assertEqual(row['point'], row['bounded'])
        self.assertEqual(row['bounded'], dict(status='ready', secondAction=1,
                                               finalState=-0.75, finalError=2.75))

    def test_ambiguous_reading_in_source_and_executable(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        rows = [r for r in self.results['rows'] if r['observed'] == 0.0625]
        self.assertEqual([r['gain'] for r in rows], [-0.0625, 0.0625, 0.1875])
        self.assertEqual([r['bounded']['secondAction'] for r in rows], [None] * 3)
        self.assertEqual([r['point']['secondAction'] for r in rows], [1] * 3)
        for program in (format_source(SOURCE), load_executable(compile_executable(SOURCE))):
            self.assertEqual(Evaluator().run(program, {'input': None}), rows[0])

    def test_offline_report_includes_all_outcomes_and_preserves_existing_files(self):
        data = json.loads(json.dumps(self.results, allow_nan=False))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'adapt.html'
            self.assertEqual(report(data, out)['kind'], 'report')
            body = out.read_text(encoding='utf-8')
            for token in ('connect-src', '同一读数', '逐组误差', '第二步动作', '换向反例',
                          '1.1799', '1.1383', '1.1439', 'data-null', 'data-sort'):
                self.assertIn(token, body)
            with self.assertRaises(FileExistsError):
                report(data, out)
            self.assertEqual(out.read_text(encoding='utf-8'), body)


if __name__ == '__main__':
    unittest.main()
