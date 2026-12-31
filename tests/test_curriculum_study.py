"""Rebuild sensor labels, course scores and the audit from scalar arithmetic."""
from itertools import permutations
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.curriculum_study import HERE, START, STEP, report, study
from tests.test_plasticity_study import infer


def signal(name, x, y):
    return {'diff': x-y, 'fault': x*y, 'x': x, 'blend': x+y, 'heavy': x+2*y}[name]


class CurriculumStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_observation_stream_and_independent_points(self):
        data = self.data
        first, window = data['windows']
        self.assertEqual((data['initial']['modules'], data['initial']['capacity']), ([], 3))
        self.assertEqual(first['tests'], {'diff': window['tests']['diff']})
        for w, names in [(first, ['diff']), (window, data['tasks'])]:
            self.assertEqual(set(w['tests']), set(names))
            for row in w['rows']:
                self.assertEqual(row['signals'], {n: signal(n, *row['x']) for n in names})
            for n, rows in w['tests'].items():
                for row in rows:
                    self.assertEqual(row['y'], signal(n, *row['x']))
                points = [r['x'] for r in w['rows']+rows]+w['probes']+w['review']+data['audit']
                self.assertEqual(len(points), len(set(map(tuple, points))))
        self.assertEqual([r['signals']['fault'] for r in window['rows']], [0, 0, 0, 0])
        self.assertEqual([r['y'] for r in window['tests']['fault']], [2, -4])

    def test_gap_ranking_and_feedback_explain_every_turn(self):
        history = self.data['arms']['adaptive']['history']
        self.assertEqual([r['name'] for r in history],
                         ['diff', 'fault', 'x', 'blend', 'heavy', 'heavy', 'heavy', None])
        self.assertEqual([r['reason'] for r in history], [
            'accepted', 'holdout', 'accepted', 'accepted', 'capacity', 'compacted', 'accepted', 'blocked'])
        bank = self.data['initial']
        for i, r in enumerate(history):
            rows = self.data['windows'][min(i, 1)]['rows']
            predictions = [[0]*len(rows)]+[[infer(bank, n, row['x']) for row in rows] for n in bank['routes']]
            gaps = {}
            for n in rows[0]['signals'].keys()-bank['routes'].keys():
                ys = [row['signals'][n] for row in rows]
                gaps[n] = min(sum(abs(a-b) for a, b in zip(p, ys)) for p in predictions)/len(rows)
            self.assertEqual(r['gaps'], gaps)
            if r['action'] == 'learn':
                eligible = set(gaps)-r['skipped'].keys()
                self.assertEqual((r['gap'], r['name']), min((gaps[n], n) for n in eligible))
            if not r['accepted']:
                self.assertEqual(bank, r['state']['bank'])
            bank = r['state']['bank']
        self.assertEqual(history[5]['released'], 1)
        self.assertEqual(history[6]['state'], history[7]['state'])
        self.assertEqual(history[-1]['skipped'], {'fault': 'holdout'})

    def test_every_order_gets_the_same_budget_and_audit(self):
        data = self.data
        self.assertEqual(len(data['audit']), 12)
        self.assertEqual(len(data['fixed']), 24)
        self.assertEqual({tuple(r['order']) for r in data['fixed']},
                         {('diff', *p) for p in permutations(['x', 'blend', 'heavy', 'fault'])})
        for arm in data['fixed']:
            attempted = [r['name'] for r in arm['history'] if r['operation'] != 'compact']
            self.assertEqual(list(dict.fromkeys(attempted)), arm['order'])
        targets = {n: [signal(n, *p) for p in data['audit']] for n in data['tasks']}
        self.assertEqual(data['targets'], targets)
        for a in [*data['fixed'], *data['arms'].values()]:
            bank = a['bank']
            self.assertLessEqual(len(bank['modules']), 3)
            self.assertLessEqual(len(a['history']), 8)
            self.assertTrue(all(0 <= r['updates'] <= 4 for r in a['history']))
            self.assertEqual(a['updates'], sum(r['updates'] for r in a['history']))
            ys = {n: [infer(bank, n, p) for p in data['audit']] for n in bank['routes']}
            self.assertEqual(a['audit']['predictions'], ys)
            hits = {n: sum(left == right for left, right in zip(ys.get(n, []), targets[n])) for n in targets}
            self.assertEqual(a['audit']['hits'], hits)
            self.assertEqual(a['audit']['passed'], [n for n in hits if hits[n] == 12])
        self.assertEqual({k: (len(a['audit']['passed']), a['updates']) for k, a in data['arms'].items()},
                         dict(adaptive=(4, 20), forget=(1, 32), freeze=(3, 16)))
        tied = [r for r in data['fixed'] if len(r['audit']['passed']) == 4]
        self.assertEqual((len(tied), min(r['updates'] for r in tied)), (16, 12))

    def test_controller_fits_each_window_in_the_default_budget(self):
        src = '''import "std/curriculum" as U;
          fn observe(p) { head([r.signals for r in input.rows if r.x == p]) }
          fn examine(name) { input.tests[name] }
          let transition = U.controller(observe,examine,input.probes,input.review);
          await transition({input:[r.x for r in input.rows],state:input.state})
        '''
        state = Evaluator().run(START, {'input':dict(bank=self.data['initial'])})
        for i,expected in enumerate(self.data['arms']['adaptive']['history']):
            window = self.data['windows'][min(i,1)]
            result = Evaluator().run(src,{'input':dict(window,state=state)})
            self.assertEqual(result['state'],expected['state'])
            self.assertEqual(result['output']['reason'],expected['reason'])
            state = result['state']

    def test_compiled_decisions_and_portable_report(self):
        start = load_executable(compile_executable(format_source(START)))
        step = load_executable(compile_executable(format_source(STEP)))
        state = Evaluator().run(start, {'input': dict(bank=self.data['initial'])})
        for i, expected in enumerate(self.data['arms']['adaptive']['history']):
            args = dict(self.data['windows'][min(i, 1)], state=state)
            actual = Evaluator().run(step, {'input': args})
            self.assertEqual(actual, expected)
            state = actual['state']
        for source in (START, STEP, (HERE/'curriculum-report.chaos').read_text(encoding='utf-8')):
            self.assertFalse(analyze(source)['diagnostics'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'course.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            text = path.read_text(encoding='utf-8')
            for label in ('选课记录', '策略对照', '独立测试', '16 / 24', '乘积', '12 步',
                          'data-tab', 'data-sort', 'connect-src'):
                self.assertIn(label, text)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), text)
