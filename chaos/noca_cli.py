"""Host-only, one-shot JSON transport for a trusted NOCA installation.

The Computer adapter selects the command and validates its response. This
transport never retries a request: killing the local client does not prove
that a target-side action was cancelled.
"""
import json
import math
import os
import selectors
import subprocess
import time

from .execution import _stop_process


_MAX_OUTPUT = 12 * 1024 * 1024
_POLL = 0.025


class NocaCLIError(RuntimeError):
    """Transport failure safe to expose without paths, arguments or output."""


def _environment(directory):
    # Keep NOCA's host-side state and gateway discovery. Do not implicitly
    # forward project settings, model keys, loader overrides or the caller's PATH.
    names = ('HOME', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR',
             'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_RUNTIME_DIR', 'XDG_CACHE_HOME',
             'DOCKER_HOST', 'DOCKER_CONFIG', 'DOCKER_CONTEXT', 'DOCKER_CERT_PATH',
             'DOCKER_TLS_VERIFY', 'SSL_CERT_FILE', 'SSL_CERT_DIR')
    env = {key: os.environ[key] for key in names if key in os.environ}
    env['PATH'] = os.pathsep.join((directory, '/opt/homebrew/bin', '/usr/local/bin',
                                   '/usr/bin', '/bin', '/usr/sbin', '/sbin'))
    return env


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError()
        obj[key] = value
    return obj


def _number(token):
    # parse_constant alone would still accept 1e999 as infinity.
    value = float(token)
    if not math.isfinite(value):
        raise ValueError()
    return value


def _integer(token):
    # Also bound decimal conversion on Python versions without an int digit cap.
    if len(token) > 4096:
        raise ValueError()
    return int(token)


def _decode(raw):
    try:
        text = raw.decode('utf-8')
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_number,
                           parse_float=_number, parse_int=_integer)
        if type(value) is not dict:
            raise ValueError()
        if '\\u' in text:
            # Escaped lone surrogates cannot be emitted as UTF-8 by the host.
            json.dumps(value, ensure_ascii=False).encode('utf-8')
        return value
    except (ValueError, RecursionError, OverflowError):
        raise NocaCLIError('NOCA CLI returned an invalid JSON object') from None


class NocaCLI:
    """Constructing a binding does not probe the host or start any processes."""

    def __init__(self, executable, timeout=15):
        if (type(executable) is not str or not os.path.isabs(executable)
                or os.path.basename(executable) in ('', '.', '..')
                or os.pathsep in os.path.dirname(executable)
                or any(ord(c) < 32 or ord(c) == 127 for c in executable)):
            raise ValueError('NOCA CLI requires an absolute host executable path')
        if type(timeout) not in (int, float) or not 0.1 <= timeout <= 120:
            raise ValueError('NOCA CLI timeout must be 0.1..120 seconds')
        self.executable = executable
        self.timeout = float(timeout)

    def __call__(self, args, *, checkpoint):
        if type(args) is not list or not args or any(type(s) is not str or '\0' in s for s in args):
            raise ValueError('Invalid NOCA CLI arguments')
        if os.name != 'posix':
            raise NocaCLIError('NOCA CLI requires a POSIX host')
        deadline = time.monotonic() + self.timeout

        def remaining():
            checkpoint()
            left = deadline - time.monotonic()
            if left <= 0:
                raise NocaCLIError('NOCA CLI timed out')
            return min(_POLL, left)

        remaining()
        directory = os.path.dirname(self.executable)
        try:
            process = subprocess.Popen(
                [self.executable, *args], cwd=directory, env=_environment(directory),
                shell=False, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except (OSError, ValueError, subprocess.SubprocessError):
            raise NocaCLIError('NOCA CLI could not start') from None
        try:
            raw = self._read(process, remaining)
        finally:
            _stop_process(process)
            process.stdout.close()
        if process.returncode != 0:
            raise NocaCLIError('NOCA CLI command failed')
        remaining()
        result = _decode(raw)
        remaining()
        return result

    @staticmethod
    def _read(process, remaining):
        data = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                delay = remaining()
                if not selector.select(delay):
                    continue
                chunk = os.read(process.stdout.fileno(), min(65536, _MAX_OUTPUT - len(data) + 1))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > _MAX_OUTPUT:
                    raise NocaCLIError('NOCA CLI response exceeds the output budget')
        # A process can close stdout before exiting. Keep checking cancellation.
        while process.poll() is None:
            time.sleep(remaining())
        return data
