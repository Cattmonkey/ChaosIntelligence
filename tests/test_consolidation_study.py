"""Cross-check the capacity experiment independently of the planner."""
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.consolidation_study import COMPACT, HERE, UNGUARDED, report, study
from tests.test_plasticity_study import infer


class ConsolidationStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_cold_start_and_separate_evidence(self):
        data = self.data
        self.assertEqual(data['initial']['modules'], [])
        self.assertEqual(data['initial']['routes'], {})
        self.assertEqual([r['operation'] for r in data['history']], ['grow', 'grow', 'residual'])
        self.assertEqual([r['updates'] for r in data['history']], [4, 4, 4])
        old = data['history'][-1]['state']
        self.assertEqual([m[0]['weights'][0] for m in old['modules']], [[1, -1], [1, 0], [0, 1]])
        self.assertEqual(len(old['modules']), old['capacity'])
        self.assertEqual(len(data['audit']), 12)
        gains = dict(diff=-1, x=0, blend=1, heavy=2)
        self.assertEqual(data['targets'], {k: [x+g*y for x, y in data['audit']] for k, g in gains.items()})
        for task in data['tasks']:
            rows = task['train'] + task['holdout']
            for row in rows:
                x, y = row['x']
                self.assertEqual(row['y'], x+gains[task['name']]*y)
            for arm in data['arms'].values():
                points = [r['x'] for r in rows] + arm['probes'] + arm['review'] + data['audit']
                self.assertEqual(len(points), len(set(map(tuple, points))))
        for k in old['routes']:
            self.assertEqual(data['before']['predictions'][k], data['targets'][k])

    def test_four_arms_readouts_and_post_growth_retention(self):
        data, arms = self.data, self.data['arms']
        self.assertIsNone(arms['direct']['plan'])
        old = data['history'][-1]['state']
        common = arms['shared']['plan']
        self.assertEqual((common['kept'], common['reviewed'], common['released']), ([1, 2], 6, 1))
        self.assertEqual(common['state']['modules'], old['modules'][1:])
        self.assertEqual(common['state']['generation'], old['generation'])
        self.assertEqual(list(arms), ['direct', 'shared', 'guarded', 'blind'])
        for arm, op, correct in zip(arms.values(), ['capacity', 'residual', 'capacity', 'grow'], [3, 4, 3, 2]):
            result, scores = arm['result'], arm['audit']
            state = result['state']
            self.assertEqual(result['operation'], op)
            self.assertEqual(result['updates'], 0 if op == 'capacity' else 4)
            if op == 'capacity':
                self.assertEqual(state, old)
            else:
                self.assertEqual(state['modules'][:-1], arm['plan']['state']['modules'])
            self.assertEqual(scores['active'], [list(range(len(state['modules'])))]*12)
            expected = {k: [infer(state, k, x) for x in data['audit']] for k in state['routes']}
            self.assertEqual(expected, scores['predictions'])
            hits = {k: sum(a == b for a, b in zip(expected.get(k, []), ys)) for k, ys in data['targets'].items()}
            self.assertEqual(hits, scores['hits'])
            self.assertEqual([k for k, n in hits.items() if n == 12], scores['correct'])
            self.assertEqual(len(scores['correct']), correct)
            self.assertEqual(arm['preserved'], [k for k in old['routes'] if k in scores['correct']])

    def test_blind_axis_case_with_and_without_default_coverage(self):
        arms = self.data['arms']
        old = self.data['history'][-1]['state']
        guarded, blind = arms['guarded'], arms['blind']
        self.assertEqual(guarded['probes'], blind['probes'])
        self.assertEqual(guarded['plan']['reason'], 'review')
        self.assertCountEqual(guarded['plan']['failed'], ['x', 'blend'])
        self.assertEqual(guarded['plan']['state'], old)
        self.assertTrue(all(y == 0 for x, y in blind['probes']+blind['review']))
        self.assertEqual(blind['plan']['kept'], guarded['plan']['kept'])
        self.assertEqual(blind['plan']['reason'], 'compacted')
        self.assertEqual(blind['audit']['hits'], dict(diff=12, x=3, blend=3, heavy=12))
        default = self.data['default']
        self.assertEqual((default['reason'], default['released'], default['state']), ('coverage', 0, old))

    def test_compiled_replay_and_report(self):
        old = self.data['history'][-1]['state']
        for source, key in ((COMPACT, 'shared'), (UNGUARDED, 'blind')):
            self.assertFalse(analyze(source)['diagnostics'])
            arm = self.data['arms'][key]
            image = load_executable(compile_executable(format_source(source)))
            values = dict(state=old, probes=arm['probes'], review=arm['review'])
            self.assertEqual(Evaluator().run(image, {'input': values}), arm['plan'])
        self.assertFalse(analyze((HERE/'consolidation-report.chaos').read_text(encoding='utf-8'))['diagnostics'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'report.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            text = path.read_text(encoding='utf-8')
            for mark in ('连接变化', '四组对照', '复核盲区', '关闭保护', 'coverage', 'M2 − M3',
                         'M3 + M4', 'ui-network-node', 'data-sort', 'data-tab', 'connect-src'):
                self.assertIn(mark, text)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), text)
