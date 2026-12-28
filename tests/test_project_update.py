"""Project updates exercise the real ZIP installer; all HTTP is in-memory."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch
from urllib.request import Request

from chaos import project_update as updates
from chaos.portable import extract_portable, PackageError
from chaos.project import main, Project
from chaos.project_environment import install, rollback, status
from chaos.project_launcher import _exclusive_command, environment_lock, selection
from test_project_environment import make_package


class Response(io.BytesIO):
    status = 200
    headers = {}


class UpdateTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.host = self.root / 'demo project'
        runtime = self.root / 'runtime'
        extract_portable(make_package(self.root / 'old', '0.79.0'), runtime)
        install(runtime, self.host)
        self.project = Project(self.host)
        self.zip = make_package(self.root / 'new', '0.80.0', project=True).read_bytes()
        self.release = self.metadata('0.80.0')
        self.asset = self.release['assets'][0]
        self.requests = []

    def metadata(self, version):
        return {
            'draft': False, 'prerelease': False, 'tag_name': 'v' + version,
            'assets': [{'name': 'Chaos-Project.zip', 'state': 'uploaded', 'size': len(self.zip),
                        'browser_download_url': f'{updates._RELEASES}/download/v{version}/Chaos-Project.zip',
                        'digest': 'sha256:' + hashlib.sha256(self.zip).hexdigest()}],
        }

    def open(self, request, timeout):
        self.assertGreater(timeout, 0)
        self.assertIsNone(request.get_header('Authorization'))
        self.requests.append(request.full_url)
        if request.full_url == updates._LATEST:
            return Response(json.dumps(self.release).encode())
        self.assertEqual(request.full_url, self.asset['browser_download_url'])
        return Response(self.zip)

    def invoke(self, *args, code=0, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(updates, 'build_opener') as opener, redirect_stdout(out), redirect_stderr(err):
            opener.return_value.open.side_effect = self.open
            self.assertEqual(main(list(args), **kwargs), code, err.getvalue())
        return json.loads(err.getvalue() if code else out.getvalue())

    def test_check_and_current_or_ahead_never_download(self):
        with environment_lock(self.host):
            result = self.invoke('update', '--check', root=self.host, environment_locked='shared')
        self.assertEqual(result['action'], 'checked')
        self.assertEqual(result['latest'], '0.80.0')
        self.assertTrue(result['available'])
        for version, action in [('0.79.0', 'current'), ('0.78.0', 'ahead')]:
            self.release = self.metadata(version)
            result = self.invoke('update', '--directory', str(self.host))
            self.assertEqual(result['action'], action)
            self.assertFalse(result['available'])
        self.assertEqual(self.requests, [updates._LATEST] * 3)
        self.assertEqual(selection(self.host)['current'], 'base')

    def test_update_uses_existing_replacement_and_rollback(self):
        (self.host / 'main.chaos').write_text('41 + 1')
        outcome = self.invoke('update', '--directory', str(self.host))
        self.assertEqual(self.requests, [updates._LATEST, self.asset['browser_download_url']])
        self.assertEqual(outcome['action'], 'updated')
        self.assertEqual(outcome['previousVersion'], '0.79.0')
        self.assertEqual(status(self.host)['version'], '0.80.0')
        self.assertEqual(rollback(self.project)['version'], '0.79.0')
        self.assertEqual((self.host / 'main.chaos').read_text(), '41 + 1')

    def test_lock_and_legacy_launcher(self):
        self.assertTrue(_exclusive_command(['update']))
        self.assertTrue(_exclusive_command(['replace', '--latest']))
        self.assertFalse(_exclusive_command(['update', '--check']))
        with environment_lock(self.host):
            result = self.invoke('update', root=self.host, environment_locked='shared', code=1)
            self.assertIn('replace --latest', result['error'])
            self.assertEqual(self.requests, [updates._LATEST])
            self.assertIn('in use', self.invoke('update', '--directory', str(self.host), code=1)['error'])
        self.assertEqual(status(self.host)['version'], '0.79.0')
        with environment_lock(self.host, exclusive=True):
            result = self.invoke('replace', '--latest', root=self.host, environment_locked=True)
            self.assertEqual(result['action'], 'updated')

    def test_reject_unexpected_selection_before_network(self):
        self.invoke('update', '--directory', str(self.host), root=self.root, code=1)
        self.assertFalse(self.requests)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['replace', 'one.zip', '--latest'], root=self.host)

    def test_existing_local_replace_remains_offline(self):
        archive = self.root / 'local.zip'
        archive.write_bytes(self.zip)
        self.assertEqual(self.invoke('replace', str(archive), root=self.host)['version'], '0.80.0')
        self.assertFalse(self.requests)

    def test_reject_invalid_metadata_or_download_without_switch(self):
        original = self.zip
        for change in [
            {'draft': True}, {'prerelease': True}, {'tag_name': 'v1.2.3-rc'},
            {'assets': []}, {'assets': [self.asset]*2},
            *({'assets': [{**self.asset, **data}]} for data in [
                {'size': -1}, {'size': True}, {'size': updates.MAX_BYTES + 1},
                {'browser_download_url': 'https://example.org/Chaos-Project.zip'},
                {'digest': None}, {'state': 'new'}, {'digest': 'sha256:' + '0' * 64},
            ]),
        ]:
            self.release = {**self.metadata('0.80.0'), **change}
            self.invoke('update', root=self.host, code=1)
        self.release = self.metadata('0.80.0')
        for data in (original[:-1], original + b'extra', b'0' * len(original)):
            self.zip = data
            self.invoke('update', root=self.host, code=1)
        self.assertEqual(selection(self.host)['current'], 'base')
        self.assertFalse((self.host / '.chaos/environments').exists())

    def test_tag_mismatch_is_refused_before_executing_candidate(self):
        self.release = self.metadata('0.81.0')
        self.asset = self.release['assets'][0]
        with patch.object(updates.env, '_probe') as probe:
            error = self.invoke('update', root=self.host, code=1)
            self.assertIn('matching the published version', error['error'])
            probe.assert_not_called()
        self.assertEqual(selection(self.host)['current'], 'base')

    def test_size_and_time_limits(self):
        with patch.object(updates, 'build_opener') as opener:
            opener.return_value.open.return_value = Response(b'12345')
            with self.assertRaisesRegex(PackageError, 'size'):
                updates._fetch(updates._LATEST, 4)
            opener.return_value.open.return_value = Response(b'1234')
            with patch.object(updates.time, 'monotonic', side_effect=[1, 60]):
                with self.assertRaisesRegex(PackageError, 'timed out'):
                    updates._fetch(updates._LATEST, 4)

    def test_redirects_and_network_errors(self):
        handler = updates._GitHubRedirects()
        for source, target in [(updates._LATEST, 'https://objects.githubusercontent.com/file'),
                               (self.asset['browser_download_url'], 'https://example.com/file')]:
            with self.assertRaises(PackageError):
                handler.redirect_request(Request(source), None, 302, '', {}, target)
        with patch.object(updates, 'build_opener') as opener:
            opener.return_value.open.side_effect = TimeoutError()
            with self.assertRaisesRegex(PackageError, 'connectivity'):
                updates.update(self.project)
        self.assertEqual(selection(self.host)['current'], 'base')
