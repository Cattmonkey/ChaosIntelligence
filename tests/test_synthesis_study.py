"""Independent sensor definitions, replay of search witnesses and out-of-sample scores."""
from itertools import product
import json
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.synthesis_study import FORECAST, HERE, SOURCE, report, study


def run_recipe(steps, x):
    for name, *args in steps:
        if name == 'mul':
            x *= args[0]
        elif name == 'add':
            x += args[0]
        elif name == 'upper':
            x = min(args[0], x)
        elif name == 'abs':
            x = abs(x)
        else:
            raise AssertionError('Unknown operation ' + name)
    return x


class SynthesisStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def check_arm(self, t, a):
        self.assertLessEqual(a['tried'], self.data['budget'])
        self.assertEqual(a['tried'], len(a['trace']))
        self.assertEqual(a['outcomes'], ['exhausted']*(a['tried']-1) +
                         [a['status']]*(self.data['budget']-a['tried']+1))
        train = {r['input']: r['expect'] for r in t['train']}
        for i, entry in enumerate(a['trace']):
            self.assertEqual(entry['errors'], sum(run_recipe(entry['steps'], x) != y for x, y in train.items()))
            e = entry['counterexample']
            if e is None:
                self.assertEqual((i + 1, a['status']), (a['tried'], 'matched'))
                self.assertEqual(entry['steps'], a['steps'])
                self.assertEqual({x: run_recipe(entry['steps'], x) for x in train}, train)
            else:
                self.assertEqual(e['expect'], train[e['input']])
                self.assertEqual(e['actual'], run_recipe(entry['steps'], e['input']))
                self.assertNotEqual(e['actual'], e['expect'])
        if a['status'] == 'matched':
            self.assertIsNone(a['trace'][-1]['counterexample'])
            outputs = [run_recipe(a['steps'], x) for x in self.data['audit']]
            self.assertEqual(a['predicted'], outputs)
            self.assertEqual(a['exact'], outputs == t['expected'])
        else:
            self.assertIn(a['status'], ('exhausted', 'unresolved'))
            self.assertIsNone(a['steps'])
            self.assertIsNone(a['predicted'])
            self.assertFalse(a['exact'])

    def test_entire_grid_and_counterexamples_replay_on_actual_inputs(self):
        d = self.data
        self.assertEqual(d['total'], 18)
        self.assertFalse(set(d['inputs']) & set(d['audit']))
        self.assertEqual(len(set(d['audit'])), 7)
        sensors = {'绝对值': abs, '上限 8': lambda v: min(v, 8), '绝对值后限幅': lambda v: min(abs(v), 10)}
        self.assertCountEqual([(t['family'], t['slope'], t['offset']) for t in d['trials']],
                              product(sensors, [2, 3, 4], [-1, 1]))
        for t in d['trials']:
            m, b = t['slope'], t['offset']
            response = sensors[t['family']]
            self.assertEqual(t['train'], [dict(input=x, expect=response(m*x+b)) for x in d['inputs']])
            self.assertEqual(t['expected'], [response(m*x+b) for x in d['audit']])
            self.assertEqual(t['empty']['library'], {})
            self.assertEqual(t['aligned']['library'], {'calibrate': [['mul', m], ['add', b]]})
            self.assertEqual(t['shifted']['library'], {'calibrate': [['mul', m], ['add', -b]]})
            for name in ('empty', 'aligned', 'shifted'):
                self.check_arm(t, t[name])

    def test_paired_scores_include_all_search_failures_and_independent_errors(self):
        d = self.data
        baseline = {i for i, t in enumerate(d['trials']) if t['empty']['exact']}
        for name in ('empty', 'aligned', 'shifted'):
            passed = {i for i, t in enumerate(d['trials']) if t[name]['predicted'] == t['expected']}
            self.assertEqual(d['scores'][name], dict(
                byBudget=[sum(d['trials'][i][name]['tried'] <= limit for i in passed)
                          for limit in range(1, d['budget']+1)],
                matched=sum(t[name]['predicted'] is not None for t in d['trials']),
                exact=len(passed), tried=sum(len(t[name]['trace']) for t in d['trials']),
                wins=len(passed-baseline), losses=len(baseline-passed)))

    def test_controls_and_compiled_search(self):
        sparse, square = self.data['sparse'], self.data['square']
        self.assertEqual(sparse['train'], [dict(input=1, expect=4), dict(input=2, expect=7)])
        self.assertEqual(sparse['expected'], [3*x+1 for x in self.data['audit']])
        self.assertEqual(square['expected'], [x*x for x in self.data['audit']])
        for t, name in ((sparse, 'empty'), (sparse, 'prior'), (square, 'empty')):
            self.check_arm(t, t[name])
        self.assertIsNone(square['empty']['steps'])
        self.assertTrue(sparse['empty']['exact'])
        self.assertFalse(sparse['prior']['exact'])
        self.assertEqual(sparse['prior']['predicted'], list(map(abs, sparse['expected'])))
        for src in (SOURCE, FORECAST, (HERE / 'synthesis-report.chaos').read_text(encoding='utf-8')):
            self.assertFalse(analyze(src)['diagnostics'])
        image = load_executable(compile_executable(format_source(SOURCE)))
        t = next(t for t in self.data['trials'] if (t['slope'], t['offset'], t['family']) == (3, 1, '绝对值后限幅'))
        brief = dict(train=t['train'], budget=self.data['budget'], library=t['aligned']['library'])
        replay = Evaluator().run(image, {'input': brief})[-1]
        self.assertEqual(replay['trace'], t['aligned']['trace'])
        self.assertEqual(replay['steps'], [['mul', 3], ['add', 1], ['abs'], ['upper', 10]])

    def test_read_only_offline_report(self):
        d = json.loads(json.dumps(self.data, allow_nan=False))
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'programs.html'
            self.assertEqual(report(d, target)['kind'], 'report')
            body = target.read_text(encoding='utf-8')
            for term in ('比较结果', '合成过程', '逐项记录', '失败案例', '正数样例', '平方任务',
                         '多一次机会', '展开生成的 Chaos 程序', '训练全部符合', 'data-tab', 'data-sort', 'connect-src'):
                self.assertIn(term, body)
            for score in d['scores'].values():
                self.assertIn(str(score['exact']) + ' / 18', body)
            with self.assertRaises(FileExistsError):
                report(d, target)
            self.assertEqual(target.read_text(encoding='utf-8'), body)


if __name__ == '__main__':
    unittest.main()
