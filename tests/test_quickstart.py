import contextlib
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import cli, project
from chaos.example_cli import example_path


class Quickstart(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        project.init_project(self.folder)
        self.original = (self.folder / 'main.chaos').read_bytes()

    def invoke(self, *args, launcher=cli.main, status=0):
        out, err = StringIO(), StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = launcher(list(args))
        self.assertEqual(code, status, err.getvalue())
        return json.loads(err.getvalue() if status else out.getvalue())

    def test_project_creates_editable_bundle_and_replays_real_checks(self):
        def execute(*args, **kwargs):
            return self.invoke(*args, '--directory', str(self.folder), launcher=project.main, **kwargs)

        with patch('webbrowser.open') as browser:
            result = execute('quickstart', '--json')
            browser.assert_not_called()
        lab = self.folder / 'chaos-lab'
        self.assertEqual(set(result['files']), {'main.chaos', 'policy.chaos'})
        self.assertEqual((lab/'main.chaos').read_bytes(), example_path('evolve').read_bytes())
        self.assertEqual(Path(result['path']), lab/'index.html')
        html = (lab/'index.html').read_text(encoding='utf-8')
        self.assertIn('候选函数', html)
        self.assertIn('<td>14</td><td>14</td><td>43</td><td>43</td>', html)
        record = execute('run', 'chaos-lab/main.chaos')
        self.assertEqual([r['accepted'] for r in record['history']], [False, True])
        self.assertIn(record['history'][1]['definitionHash'], html)
        execute('run', 'chaos-lab/main.chaos', '--input-json', '"report"', '--html', 'again.html')
        self.assertEqual((lab/'index.html').read_bytes(), (self.folder/'again.html').read_bytes())
        self.assertEqual(self.original, (self.folder/'main.chaos').read_bytes())

    def test_open_is_explicit_and_never_reuses_user_directory(self):
        target = self.folder / 'my lab'
        with patch('webbrowser.open', return_value=True) as browser:
            result = self.invoke('quickstart', str(target), '--open', '--json')
            browser.assert_called_once_with((target/'index.html').as_uri())
            self.assertTrue(result['opened'])
            (target/'main.chaos').write_text('my work')
            self.invoke('quickstart', str(target), '--open', '--json', status=1)
            self.assertEqual(browser.call_count, 1)
            self.assertEqual((target/'main.chaos').read_text(), 'my work')

    def test_rejects_escapes_and_cleans_only_own_new_files_on_failure(self):
        for name in ('../lab', '.git/lab', '.chaos/lab', 'main.chaos'):
            self.invoke('quickstart', name, '--directory', str(self.folder), '--json',
                        launcher=project.main, status=1)
        target = self.folder / 'partial'
        def race(*args):
            (target/'index.html').write_text('already here')
            raise FileExistsError('concurrent creation')
        with patch('chaos.quickstart.save_html', side_effect=race):
            self.invoke('quickstart', str(target), '--json', status=1)
        self.assertEqual(list(target.iterdir()), [target/'index.html'])
        self.assertEqual((target/'index.html').read_text(), 'already here')
