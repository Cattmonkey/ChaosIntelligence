"""The launcher and the installed CLI share one catalog and UI exporter."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import cli, project
from chaos.example_cli import EXAMPLES, example_path
from chaos.framework import Framework


class ExampleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / 'my project'
        project.init_project(self.app)

    def invoke(self, *args, entry=cli.main, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                status = entry(list(args))
            except SystemExit as exc:
                status = exc.code
        self.assertEqual(status, code, err.getvalue())
        return out.getvalue() if not code else err.getvalue()

    def test_catalog_and_show_are_offline_and_bound_to_runtime(self):
        with project.working_directory(self.root), patch.object(Framework, 'start', side_effect=AssertionError):
            local = Path('examples/showcase/live-report.chaos')
            local.parent.mkdir(parents=True)
            local.write_text('throw "shadow"')
            catalog = json.loads(self.invoke('examples', '--json'))
            self.assertEqual(set(catalog), set(EXAMPLES))
            for key in catalog:
                self.assertTrue(example_path(key).is_file())
                self.assertEqual(self.invoke('examples', 'show', key, entry=project.main),
                                 example_path(key).read_text(encoding='utf-8'))
            self.assertIn('PyTorch', self.invoke('examples'))
            self.invoke('examples', 'show', '../main.chaos', code=2)
            self.invoke('run', '--example', '../main.chaos', code=2)

    def test_bundled_program_inputs_and_local_imports(self):
        evolve = json.loads(self.invoke('run', '--example', 'evolve'))
        self.assertEqual(evolve['active'], 14)
        alt = json.loads(self.invoke('run', '--example', 'quantum', '--input-json', '0'))
        self.assertAlmostEqual(alt['correctedZero'], 0)

    def test_project_output_and_source_cli_agree(self):
        original = (self.app / 'main.chaos').read_bytes()
        for name in ('page', 'report', 'slides'):
            result = json.loads(self.invoke('run', '--example', name))
            expected = Framework.ui_export(result['$ui'])
            dest = self.app / (name + '.html')
            receipt = json.loads(self.invoke('run', '--directory', str(self.app), '--example',
                                             name, '--html', dest.name, entry=project.main))
            self.assertEqual(receipt, {'path': str(dest), 'kind': name, 'hash': expected['hash']})
            self.assertEqual(dest.read_bytes(), expected['content'].encode('utf-8'))
            self.assertIn('connect-src', expected['content'])
        self.assertEqual((self.app / 'main.chaos').read_bytes(), original)

    def test_custom_source_and_exclusive_creation(self):
        path = self.root / 'custom.html'
        source = example_path('page').read_text(encoding='utf-8')
        self.invoke('run', '-c', source, '--html', str(path))
        self.assertTrue(path.read_text(encoding='utf-8').startswith('<!doctype html>'))
        with patch.object(Framework, 'start', side_effect=AssertionError):
            self.assertIn('overwrite', self.invoke('run', '-c', '42', '--html', str(path), code=1))
            for bad in ('main.chaos', '../outside.html', '.chaos/bad.html', 'missing/bad.html'):
                self.invoke('run', '--directory', str(self.app), '--example', 'report',
                            '--html', bad, entry=project.main, code=1)
        dest = self.root / 'no.html'
        self.assertIn('--html', self.invoke('run', '-c', '42', '--html', str(dest), code=1))
        self.assertFalse(dest.exists())

    def test_conflicting_arguments_fail_before_evaluation(self):
        for entry in (cli.main, project.main):
            for options in (('-c', '2'), ('file.chaos',), ('--stream', '--html', 'a.html'),
                            ('--interactive', '--html', 'a.html')):
                self.invoke('run', '--example', 'report', *options, entry=entry, code=2)
        self.invoke('run', '--example', 'report', '--root', '.', code=2)
