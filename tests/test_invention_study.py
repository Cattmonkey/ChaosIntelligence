"""Verify actual sensor calls, hidden-task balance and independent model audits."""
from itertools import product
from pathlib import Path
import tempfile
import unittest

from chaos import compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.invention_study import (
    AUDIT, CREATE, EXAM, GAINS, HERE, PAIRS, PREDICT, STEP, lesson, report, study,
)


class InventionStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_balanced_environments_and_feedback_ablation(self):
        for name, stream in self.data['streams'].items():
            tasks = list(product(reversed(PAIRS), GAINS)) if name == 'blocks' else [
                (p, g) for g in GAINS for p in PAIRS]
            observed = {k: a['scores']['passed'] for k, a in stream.items()}
            self.assertEqual(observed, dict(feedback=6 if name == 'blocks' else 5,
                                            rotation=6 if name == 'blocks' else 1,
                                            reset=4, sweep=12))
            for key, arm in stream.items():
                rows = arm['trials']
                self.assertEqual([(tuple(t['pair']), t['gain']) for t in rows], tasks)
                state = self.data['initial']
                for t in rows:
                    self.assertEqual(t['order'], state['order'])
                    self.assertEqual(t['misses'], state['misses'] if key == 'feedback' else 0)
                    r = t['decision']
                    self.assertEqual(r['state']['turn'], state['turn']+1)
                    if not r['accepted']:
                        self.assertEqual(r['state']['bank'], state['bank'])
                    if key in ('feedback', 'rotation'):
                        state = r['state']
                sweep = key == 'sweep'
                self.assertEqual(arm['budget'], 3 if sweep else 1)
                scores = arm['scores']
                self.assertEqual(scores['probes'], 24 if sweep else 12)
                self.assertEqual(scores['queries'], 48+scores['probes'])
                self.assertEqual(scores['passed'], sum(t['passed'] for t in rows))
                self.assertEqual(scores['tried'], 8*scores['passed'])
                self.assertEqual(scores['exams'], scores['passed'])

    def test_sample_separation_calls_and_predictions(self):
        reference = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
        for stream in self.data['streams'].values():
            for arm in stream.values():
                for t in arm['trials']:
                    i, j = t['pair']
                    r = t['decision']
                    self.assertEqual(r['name'], 'sensor')
                    self.assertEqual(r['queries'], len(t['readings']))
                    self.assertEqual(r['probes'], t['order'][:len(r['probes'])])
                    mixed = [[int(k in p) for k in range(3)] for p in r['probes']]
                    points = [v['x'] for v in t['readings']]
                    self.assertEqual(points, reference+mixed)
                    pool = list(map(tuple, points))+list(EXAM)+list(AUDIT)
                    self.assertEqual(len(pool), len(set(pool)))
                    for row in t['readings']+t['tests']:
                        self.assertEqual(row['y'], t['gain']*row['x'][i]*row['x'][j])
                    self.assertEqual(t['expected'], [t['gain']*x[i]*x[j] for x in AUDIT])
                    self.assertEqual(r['accepted'], t['pair'] in r['probes'])
                    if not r['accepted']:
                        self.assertEqual((r['reason'], t['tests'], t['observed']), ('quiet', [], None))
                        self.assertFalse(t['passed'])
                        continue
                    self.assertEqual(r['probes'][-1], t['pair'])
                    self.assertEqual([tuple(v['x']) for v in t['tests']], list(EXAM))
                    self.assertEqual(r['errors'], [0, 0])
                    self.assertEqual(r['architecture']['weights'], [t['gain']/4, -t['gain']/4])
                    self.assertEqual(t['observed'], t['expected'])
                    self.assertTrue(t['passed'])

    def test_compiled_lesson_and_portable_report(self):
        for source in (STEP, CREATE, PREDICT, (HERE/'invention-report.chaos').read_text(encoding='utf-8')):
            self.assertFalse(analyze(source)['diagnostics'])
        compiled = load_executable(compile_executable(format_source(STEP)))
        control = self.data['streams']['blocks']['sweep']['trials'][0]
        actual = lesson(compiled, self.data['initial'], 3, (1, 2), 1)
        self.assertEqual(actual, {k: control[k] for k in actual})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'study.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            html = path.read_text(encoding='utf-8')
            for term in ('策略对照', '逐轮回放', '拆开一次学习', '0.125', 'data-sort', 'data-tab',
                         'ui-network-node', 'connect-src'):
                self.assertIn(term, html)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), html)
