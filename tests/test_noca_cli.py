"""Exercise the host-only transport using a local Python stand-in."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from chaos.noca_cli import NocaCLI, NocaCLIError


def tick():
    pass


class Configuration(unittest.TestCase):
    def test_validation_is_cold(self):
        missing = os.path.abspath('absent-noca-test')
        with patch('subprocess.Popen', side_effect=AssertionError('started')), \
             patch('chaos.noca_cli._environment', side_effect=AssertionError('read environment')):
            NocaCLI(missing)
            for path in ('', 'noca', './noca', os.path.dirname(missing) + os.sep,
                         missing + '\0', missing + '\n', False, 123):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    NocaCLI(path)
            for timeout in (True, 0, -1, float('nan'), float('inf'), '2', 121):
                with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                    NocaCLI(missing, timeout)
            for args in ([], 'task', ('task',), [b'task'], ['task', None], ['bad\0argument']):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    NocaCLI(missing)(args, checkpoint=tick)


@unittest.skipUnless(os.name == 'posix', 'NOCA host CLI targets macOS and Linux')
class LocalCommands(unittest.TestCase):
    def call(self, script, *args, timeout=10, checkpoint=tick):
        return NocaCLI(sys.executable, timeout)(['-I', '-S', '-c', script, *args],
                                                checkpoint=checkpoint)

    def test_fixed_cwd_direct_arguments_environment_and_no_stdin(self):
        argv = ['task', '--json', '{"input":"你好 + $HOME"}', '|', '*', 'two words']
        script = """
import json, os, sys
print(json.dumps(dict(args=sys.argv[1:], cwd=os.getcwd(), home=os.getenv('HOME'),
    docker=os.getenv('DOCKER_HOST'), project=os.getenv('CHAOS_TEST_PRIVATE'),
    path=os.getenv('PATH'), stdin=sys.stdin.read())))
"""
        with tempfile.TemporaryDirectory() as tmp:
            fake = dict(PATH='.:relative', HOME=tmp, DOCKER_HOST='unix:///fixture.sock',
                        CHAOS_TEST_PRIVATE='not-for-the-child')
            with patch.dict(os.environ, fake):
                value = self.call(script, *argv)
            self.assertEqual(value['args'], argv)
            self.assertEqual(value['home'], tmp)
            self.assertEqual(value['docker'], fake['DOCKER_HOST'])
            self.assertIsNone(value['project'])
            self.assertTrue(all(os.path.isabs(p) for p in value['path'].split(os.pathsep)))
            self.assertTrue(Path(value['cwd']).samefile(Path(sys.executable).parent))
            self.assertEqual(value['stdin'], '')

    def test_strict_object_validation(self):
        emit = 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))'
        for raw in (b'', b'[]', b'null', b'{}{}', b'{"x":"\xff"}', b'{"x":"\\ud800"}',
                    b'{"tree":[{"x":0,"\\u0078":1}]}', b'{"v":NaN}', b'{"v":[Infinity]}',
                    b'{"v":-Infinity}', b'{"v":1e999}', b'{"v":' + b'9' * 5000 + b'}'):
            with self.subTest(raw=raw[:30]), self.assertRaisesRegex(NocaCLIError, 'JSON'):
                self.call(emit, raw.hex())
        good = {'ok': True, 'title': '🚀', 'nested': [1.1, 2, None]}
        self.assertEqual(self.call(emit, json.dumps(good).encode().hex()), good)

    def test_failed_process_cannot_publish_data_or_diagnostics(self):
        with self.assertRaises(NocaCLIError) as error:
            self.call('import sys; print(\'{"sensitive":true}\'); '
                      'sys.stderr.write("sensitive"*200000); sys.exit(3)', 'sensitive')
        self.assertNotIn('sensitive', str(error.exception))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(NocaCLIError) as error:
                NocaCLI(os.path.join(tmp, 'sensitive'))(['sensitive'], checkpoint=tick)
            self.assertNotIn('sensitive', str(error.exception))

    def test_output_budget_includes_whitespace_and_rejects_instead_of_truncating(self):
        script = 'import sys; sys.stdout.write("{}" + " " * (int(sys.argv[1])-2))'
        with patch('chaos.noca_cli._MAX_OUTPUT', 150000):
            self.assertEqual(self.call(script, '150000'), {})
            with self.assertRaisesRegex(NocaCLIError, 'budget'):
                self.call(script, '150001')

    def test_deadline_also_applies_after_stdout_closes(self):
        start = time.monotonic()
        with self.assertRaisesRegex(NocaCLIError, 'timed out'):
            self.call('import os,time; os.close(1); time.sleep(30)', timeout=0.2)
        self.assertLess(time.monotonic() - start, 5)

    def test_cancellation_before_and_during_execution_reaps_child(self):
        class Cancelled(Exception):
            pass
        calls = []
        def cancel():
            raise Cancelled()
        launch = subprocess.Popen
        def record(*a, **kw):
            proc = launch(*a, **kw)
            calls.append(proc)
            return proc
        def stop_when_running():
            if calls:
                cancel()
        with patch('subprocess.Popen', side_effect=record):
            with self.assertRaises(Cancelled):
                self.call('print("{}")', checkpoint=cancel)
            self.assertEqual(calls, [])
            with self.assertRaises(Cancelled):
                self.call('import time; time.sleep(30)', checkpoint=stop_when_running)
        self.assertEqual(len(calls), 1)
        self.assertIsNotNone(calls[0].returncode)
        self.assertTrue(calls[0].stdout.closed)
