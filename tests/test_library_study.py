"""Check generated functions on three sensor families, before and after a new reading."""
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from chaos.ide_language import analyze
from examples.feedback.library_study import SOURCE, audit, report, restarts


class LibraryStudyTests(unittest.TestCase):
    def test_cross_process_replay_and_independent_extrapolation(self):
        self.assertFalse(analyze(SOURCE)['diagnostics'])
        packet = restarts()
        self.assertEqual(packet['learn']['revision'], 1)
        self.assertEqual(packet['after'], packet['recall'])
        self.assertEqual(packet['after']['value'], 8)
        self.assertEqual(packet['rejected']['status'], 'rejected')
        self.assertEqual(packet['rejected']['revision'], 1)

        data = audit()
        packet['audit'] = data
        self.assertEqual(data['total'], 18)
        self.assertEqual([r['exact'] for r in data['rows']], [6, 6, 0])
        self.assertEqual([r['baselineExact'] for r in data['rows']], [6, 0, 0])
        self.assertEqual(data['inputs'], [-6, -5, -3, 7, 8, 9])
        fresh = [-10, -1, 0, 5, 6, 10, 20]
        self.assertEqual(data['followup'], dict(extra=7, inputs=fresh, before=12, after=18,
                                                 regressed=0, reused=18))
        self.assertFalse(set(fresh) & set(data['inputs'] + [1, 2, 3, -2, 4]))
        seen = set()
        for t in data['trials']:
            m, b = t['slope'], t['offset']
            family = t['family']
            seen.add((family, m, b))
            self.assertEqual(t['revision'], 1)
            self.assertEqual((t['update']['revision'], t['update']['parent']), (2, 'sensor'))
            self.assertEqual(t['baseline'], [m * x + b for x in data['inputs']])
            old = [m * x + b for x in fresh]
            if family == '绝对值':
                old = list(map(abs, old))
            self.assertEqual(t['before'], old)
            if family == '区间外饱和':
                self.assertEqual(t['update']['winner'], ['linear', 'ceiling'])
                self.assertEqual(t['after'], [m * min(x, 5) + b for x in fresh])
            else:
                self.assertEqual(t['after'], old)
            self.assertEqual(t['after'], t['freshExpected'])
        self.assertEqual(len(seen), 18)
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'checked.html'
            report(json.loads(json.dumps(packet)), dest)
            # Syntax highlighting wraps adjacent tokens in separate spans.
            fragments = []
            class Text(HTMLParser):
                def handle_data(self, data):
                    fragments.append(data)
            parser = Text()
            parser.feed(dest.read_text(encoding='utf-8'))
            parser.close()
            content = ''.join(fragments)
            for phrase in ('多看一次', '线性', '区间外饱和', '独立测试', 'linear → ceiling', 'abs(f0(x))',
                           '18 个新版本', '返回 8', '同一组新输入'):
                self.assertIn(phrase, content)
            with self.assertRaises(FileExistsError):
                report(packet, dest)
