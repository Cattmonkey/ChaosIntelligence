"""Check the offline view independently of the function search and its database."""
from pathlib import Path
import tempfile
import unittest

from chaos import Framework, compile_executable, load_executable
from chaos.example_cli import save_html
from chaos.ide_language import analyze, format_source

SOURCE = (Path(__file__).resolve().parents[1] / 'examples/feedback/library-report.chaos').read_text(encoding='utf-8')


def observation():
    linear = dict(authors=['scale'], steps=2, training=True, holdout=True, counterexample=None)
    magnitude = dict(authors=['scale', 'positive'], steps=3, training=True, holdout=True)
    miss = dict(linear, holdout=False, counterexample=dict(input=-5, actual=-19, expect=19))
    return dict(
        learn=dict(revision=7, tasks=[
            dict(name='sensor', winner=linear['authors'], parent=None, attempts=[linear]),
            dict(name='distance', winner=magnitude['authors'], parent='sensor', attempts=[
                miss, dict(authors=['positive'], steps=1, training=False, holdout=False), magnitude]),
        ]),
        recall=dict(revision=7, name='distance', argument=-2, value=7, checked=11,
                    source='fn from_sensor(x) { x * 4 + 1 }\nfn distance(x) { abs(from_sensor(x)) }\ndistance(input)'),
        rejected=dict(revision=7, status='rejected'),
    )


class LibraryReportTests(unittest.TestCase):
    def test_rendered_evidence_survives_format_and_compilation(self):
        packet = observation()
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        artifact = Framework.evaluate(SOURCE, {'input': packet})
        for code in (format_source(SOURCE), load_executable(compile_executable(SOURCE))):
            self.assertEqual(Framework.evaluate(code, {'input': packet}), artifact)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'review.html'
            self.assertEqual(save_html(artifact, target)['kind'], 'report')
            body = target.read_text(encoding='utf-8')
            for fragment in ('独立 3 个', '组合 1 个', '共 3 个方案通过', '输入 -5', '返回 -19',
                             '期望值是 19', 'scale → positive', 'distance(-2)，返回 7', '回放 11 个',
                             'from_sensor', '<td>sensor</td>', '仍保持首次入库时的修订号',
                             'connect-src', 'data-tab', 'data-sort'):
                self.assertIn(fragment, body)
            self.assertNotIn('独立测试', body)
            self.assertEqual(body.count('<td>入库</td>'), 2)
            self.assertEqual(body.count('<td>7</td>'), 3)

    def test_optional_independent_audit_counts_tasks_and_baselines(self):
        packet = observation()
        packet['audit'] = dict(total=10, inputs=[-11, 19], rows=[
            dict(name='线性', tasks=2, accepted=2, exact=2, baselineExact=2),
            dict(name='绝对值', tasks=5, accepted=4, exact=3, baselineExact=0),
            dict(name='区间外饱和', tasks=3, accepted=2, exact=0, baselineExact=0),
        ])
        artifact = Framework.evaluate(SOURCE, {'input': packet})
        body = Framework.ui_export(artifact['$ui'], format='html')['content']
        for text in ('独立测试 · 按任务计数', '另取 10 个任务', '测试输入为 -11、19', '没有触及传感器上限',
                     '<td>绝对值</td><td>5</td><td>4</td><td>3</td><td>0</td>',
                     '<td>合计</td><td>10</td><td>8</td><td>5</td><td>2</td>'):
            self.assertIn(text, body)
        for empty in (None, dict(rows=[], inputs=[0]), dict(rows=packet['audit']['rows'], inputs=[])):
            data = dict(packet, audit=empty)
            blank = Framework.evaluate(SOURCE, {'input': data})
            self.assertNotIn('独立测试', blank['$ui']['source'])

    def test_absent_counterexample_and_different_revision_are_not_invented(self):
        packet = observation()
        packet['learn']['tasks'][1]['attempts'][0].pop('counterexample')
        packet['rejected']['revision'] += 1
        packet['recall']['source'] = '"</code><script>alert(1)</script>"'
        artifact = Framework.evaluate(SOURCE, {'input': packet})
        body = Framework.ui_export(artifact['$ui'], format='html')['content']
        self.assertIn('本次没有记录', body)
        self.assertNotIn('仍保持首次入库时的修订号', body)
        self.assertIn('<td>8</td>', body)
        self.assertNotIn('<script>alert(1)</script>', body)


if __name__ == '__main__':
    unittest.main()
