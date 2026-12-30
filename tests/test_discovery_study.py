"""Independent sensor equations and observed query budgets for the offline study."""
from itertools import permutations, product
from pathlib import Path
import tempfile
import unittest

from chaos import compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.discovery_study import HERE, SOURCE, abstraction, experiment, report, study


class DiscoveryStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_every_fixed_order_and_all_hidden_sensors_share_the_same_budget(self):
        d = self.data
        self.assertEqual((d['total'], d['budget']), (18, 2))
        self.assertFalse(set(d['audit']) & (set(d['pool']) | set(d['known'])))
        schedules = list(permutations(d['pool'], 2))
        self.assertEqual([tuple(arm['points']) for arm in d['fixed']], schedules)
        self.assertEqual(len(schedules), 12)
        self.assertEqual(d['active'], dict(identified=18, exact=18, calls=30))
        self.assertEqual(d['mean'], dict(identified=10, exact=10, calls=31.5))
        self.assertEqual((d['best']['exact'], d['best']['calls']), (18, 30))
        self.assertIn(d['best'], d['fixed'])
        for row in d['fixed']:
            x, y = row['points']
            identified = 18 if -4 in (x, y) and max(x, y) > 5 else 6
            self.assertEqual((row['identified'], row['exact']), (identified, identified))
            self.assertEqual(row['calls'], 36 if x == 4 else 30)
        names = {'线性': 'line', '绝对值': 'magnitude', '区间外饱和': 'saturated'}
        self.assertCountEqual([(t['family'], t['slope'], t['offset']) for t in d['trials']],
                              product(names, (2, 3, 4), (-1, 1)))
        for t in d['trials']:
            m, b = t['slope'], t['offset']
            targets = {'line': lambda x: m*x+b, 'magnitude': lambda x: abs(m*x+b),
                       'saturated': lambda x: m*min(x, 5)+b}
            target = targets[names[t['family']]]
            expected = list(map(target, d['audit']))
            self.assertEqual(t['expected'], expected)
            self.assertEqual(len(t['fixed']), len(schedules))
            for arm, plan in zip([t['active'], *t['fixed']], [(-4, 6), *schedules]):
                remaining = set(targets)
                history = []
                for x in plan:
                    n = len(remaining)
                    if n == 1:
                        break
                    remaining = {name for name in remaining if targets[name](x) == target(x)}
                    history.append((x, target(x), n, len(remaining)))
                self.assertEqual([(r['input'], r['actual'], r['before'], r['after']) for r in arm['history']], history)
                self.assertCountEqual(arm['remaining'], remaining)
                self.assertEqual(arm['status'], 'identified' if len(remaining) == 1 else 'exhausted')
                self.assertEqual(arm['predicted'], expected if len(remaining) == 1 else None)

    def test_counterexamples_and_compiled_audit(self):
        limited, missing, wrong = self.data['exceptions']
        self.assertEqual(limited['status'], 'ambiguous')
        self.assertEqual([row['input'] for row in limited['history']], [6])
        self.assertCountEqual(limited['remaining'], ['line', 'magnitude'])
        self.assertIsNone(limited['predicted'])
        self.assertEqual(missing['status'], 'contradiction')
        self.assertEqual(missing['remaining'], [])
        self.assertIsNone(missing['predicted'])
        self.assertEqual(wrong['status'], 'identified')
        self.assertEqual(wrong['remaining'], ['line'])
        self.assertNotEqual(wrong['predicted'], wrong['expected'])
        self.assertFalse(analyze(SOURCE)['diagnostics'])
        image = load_executable(compile_executable(format_source(SOURCE)))
        actual = experiment(image, lambda x: abs(3*x+1))
        ref = next(t for t in self.data['trials'] if (t['family'], t['slope'], t['offset']) == ('绝对值', 3, 1))
        self.assertEqual(actual, {k: ref[k] for k in actual})

    def test_report_reuses_measured_calls_and_conditionally_shows_shared_code(self):
        template = (HERE / 'discovery-report.chaos').read_text(encoding='utf-8')
        self.assertFalse(analyze(template)['diagnostics'])
        shared = abstraction()
        self.assertEqual(shared['steps'], [['abs'], ['mul', 2], ['add', 1]])
        self.assertEqual(shared['outputs'], [9, 1, 11])
        self.assertEqual((shared['revision'], shared['transfer']['revision']), (1, 2))
        self.assertEqual(shared['transfer']['selection']['remaining'], ['reused'])
        self.assertEqual(shared['transfer']['selection']['history'],
                         [dict(input=-1, actual=3, before=2, after=1, worst=1, squares=2)])
        self.assertEqual(shared['recalled'], dict(name='center', revision=2, argument=-8, value=17, checked=5))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'active.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            body = path.read_text(encoding='utf-8')
            for line in ('主动选点与最佳固定顺序持平', '18 / 18', '10 / 18', '补测 31.5 次',
                         '-4 ↦ -9', '3 → 2 → 1', '唯一但误判', '输入 8，预测 25，实测 22',
                         'data-tab', 'data-sort', 'connect-src'):
                self.assertIn(line, body)
            self.assertNotIn('共享函数', body)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            target = path.with_name('shared.html')
            report(dict(self.data, abstraction=shared), target)
            html = target.read_text(encoding='utf-8')
            for line in ('共享函数', 'left、right、rear', '15 个原有样例', 'center(-8) 返回 17', '共节省 3 个单位',
                         '<td>-4</td><td>9</td>', '>shared</span>', '未测量运行速度'):
                self.assertIn(line, html)
