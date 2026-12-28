"""Check which subsystems new interpreters load, independent of machine speed."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StartupTests(unittest.TestCase):
    def isolated(self, code):
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(
                [sys.executable, '-I', '-S', '-B', '-c',
                 'import sys\nsys.path.insert(0, sys.argv.pop(1))\n' + code, str(ROOT)],
                cwd=folder, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_discovery_needs_no_runtime_or_adapter(self):
        self.isolated("""
import chaos
assert 'Framework' in dir(chaos)
assert not hasattr(chaos, 'MissingExport')
from chaos import cli, project
from contextlib import redirect_stdout
from io import StringIO
for entry, actions in (
    (cli.main, [['--version'], ['--help'], ['run', '--help'], ['examples'], ['docs', 'list']]),
    (project.main, [['--help'], ['run', '--help'], ['examples', 'show', 'report']]),
):
    for args in actions:
        with redirect_stdout(StringIO()) as result:
            try:
                status = entry(args)
            except SystemExit as exc:
                status = exc.code
        assert status == 0 and result.getvalue(), (args, status)
heavy = {'chaos.' + name for name in ('language', 'framework', 'runtime', 'store',
         'server', 'client', 'device_serial', 'mobile_mcp', 'debugger')}
heavy.update(('sqlite3', 'openai', 'torch'))
assert not heavy.intersection(sys.modules), heavy.intersection(sys.modules)
""")

    def test_execution_keeps_the_normal_runtime_without_unused_transports(self):
        self.isolated("""
from chaos import cli
assert cli.main(['-c', 'fn twice(x){x*2};twice(21)']) == 0
assert 'chaos.runtime' in sys.modules
for name in ('server', 'client', 'device_serial', 'noca', 'mobile_mcp', 'debugger'):
    assert 'chaos.' + name not in sys.modules, name
""")

    def test_sdk_exports_are_the_original_objects(self):
        self.isolated("""
import chaos
assert len(chaos.__all__) == len(set(chaos.__all__))
assert set(chaos.__all__) <= set(dir(chaos))
from chaos import *
from chaos.framework import Framework as RealFramework
from chaos.device_serial import SerialHID as RealHID
from chaos.compiler import compile_program as real_compile
assert Framework is RealFramework and SerialHID is RealHID and compile_program is real_compile
for name in chaos.__all__:
    assert globals()[name] is getattr(chaos, name) is vars(chaos)[name]
""")

    @unittest.skipIf(os.name == 'nt', 'The source command here is POSIX')
    def test_interpreter_probe_does_not_run_the_site_hook_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / 'sitecustomize.py').write_text(
                'with open("visits", "a") as f: f.write("v")\n', encoding='utf-8')
            env = {**os.environ, 'CHAOS_PYTHON': sys.executable,
                   'PYTHONPATH': folder, 'PYTHONDONTWRITEBYTECODE': '1'}
            result = subprocess.run([str(ROOT / 'bin/chaos'), '--version'], cwd=folder,
                                    env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((base / 'visits').read_text(), 'v')
