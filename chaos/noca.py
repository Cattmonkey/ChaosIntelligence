"""A registered Computer backed by one dedicated NVIDIA NOCA Lite sandbox.

Only the host names the target, executable, navigation destinations and commands.
Lite's send/view/terminate operate on *the running session*, not a supplied ID.
Verify the binding and request ledger before each use and never auto-recover a
lost writer. The host must also exclude other writers outside this Engine.
"""
import base64
import binascii
import json
import re
from urllib.parse import urlsplit
from uuid import uuid4

from .computer_adapters import ComputerSpec, MAX_IMAGE_BYTES, _decode_image, prepare_computer_image
from .computer_schema import validate_action, validate_url
from .extensions import valid_name
from .language import LanguageError
from .noca_cli import NocaCLI


_DESKTOP = ('point', 'input', 'press', 'scroll')
_ROUTES = {
    ('computer', '/actions'): ('computer.actions', True),
    ('terminal', '/command/execute'): ('terminal.command_execute', True),
    ('browser', '/session/count'): ('browser.session_count', False),
    ('browser', '/session/initiate'): ('browser.session_create', True),
    ('browser', '/session/cleanup'): ('browser.session_cleanup', True),
    ('browser', '/navigation/go_to_url'): ('browser.navigate', True),
    ('browser', '/state/get_current_state'): ('browser.current_state', False),
}


def _require(condition, message):
    if not condition:
        raise RuntimeError('NOCA Lite: ' + message)


def noca_computer(name, sandbox, vm, executable, *, desktop=False, urls=None, recipes=None, timeout=15):
    """Declare a cold, observe-only by default binding. No discovery or VM creation."""
    for identifier in (sandbox, vm):
        if type(identifier) is not str or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}', identifier):
            raise ValueError('Invalid NOCA sandbox or VM identifier')
    if type(desktop) is bool:
        actions = _DESKTOP if desktop else ()
    elif (type(desktop) is list and all(item in _DESKTOP for item in desktop)
          and len(desktop) == len(set(desktop))):
        actions = tuple(desktop)
    else:
        raise ValueError('NOCA desktop must be boolean or a unique list of desktop actions')
    urls = [] if urls is None else urls
    if type(urls) is not list or len(urls) > 32:
        raise ValueError('Expected at most 32 NOCA navigation URLs')
    try:
        for url in urls:
            validate_url(url)
            if url != url.strip() or '\\' in url:
                raise ValueError('Invalid NOCA navigation URL')
    except LanguageError:
        raise ValueError('Invalid NOCA navigation URL') from None
    if len(set(urls)) != len(urls):
        raise ValueError('Duplicate NOCA navigation URL')
    recipes = {} if recipes is None else recipes
    if type(recipes) is not dict or len(recipes) > 32:
        raise ValueError('Expected at most 32 NOCA terminal recipes')
    for key, value in recipes.items():
        valid_name(key)
        if type(value) is not str or not value.strip() or len(value) > 2048 or '\0' in value:
            raise ValueError('Invalid NOCA terminal recipe')
    cli = NocaCLI(executable, timeout)
    if urls:
        actions += ('navigate',)
    if recipes:
        actions += ('terminal',)
    destinations, commands = frozenset(urls), dict(recipes)

    def factory(context):
        return _Computer(_Session(cli, sandbox, vm), actions, destinations, commands)

    return ComputerSpec(name, factory, description='NVIDIA NOCA Lite · dedicated virtual machine',
                        profile='noca-lite/0.0.2', resource_id='noca-vm:' + vm,
                        actions=actions, observe_only=not actions)


class _Session:
    def __init__(self, cli, sandbox, vm):
        self.cli, self.sandbox, self.vm = cli, sandbox, vm
        self.timeout = max(1, int(cli.timeout) - 1)
        self.id = uuid4().hex
        self.active = self.uncertain = False
        self.count = self.seq = 0

    def _status(self, result, status):
        _require(result.get('session_id') == self.id and result.get('status') == status
                 and type(result.get('request_count')) is int and result['request_count'] == self.count,
                 'session ownership or request history changed')

    def _guard(self, check):
        record = self.cli(['sandbox', 'status', self.sandbox, '--output', 'json'], checkpoint=check).get('sandbox')
        _require(type(record) is dict and record.get('id') == self.sandbox
                 and record.get('interface') == 'lite' and record.get('agent_runtime') == 'native'
                 and record.get('linked_vm') == self.vm and record.get('state') in ('running', 'ready'),
                 'expected a ready Lite sandbox linked to the configured VM')
        prefix = ['task', 'session']
        if not self.active:
            self.uncertain = True
            start = self.cli(prefix + ['start', self.sandbox, '--session-id', self.id], checkpoint=check)
            self._status(start, 'running')
            self.active = True
            self.uncertain = False
        else:
            current = self.cli(prefix + ['status', self.sandbox, '--limit', '1'], checkpoint=check)
            self._status(current, 'running')
            rows = current.get('requests')
            _require(type(rows) is list and len(rows) == min(1, self.count)
                     and (not rows or type(rows[0]) is dict and type(rows[0].get('seq')) is int
                          and rows[0]['seq'] == self.seq), 'unexpected session activity')

    def _request(self, args, check):
        _require(not self.uncertain, 'inspect the target before continuing')
        self._guard(check)
        check()
        self.uncertain = True
        response = self.cli(args, checkpoint=check)
        seq = response.get('seq')
        _require(response.get('session_id') == self.id and type(seq) is int and self.seq < seq < 2**63,
                 'stale or foreign response')
        self.seq = seq
        self.count += 1
        return response

    def view(self, check):
        result = self._request(['task', 'view', self.sandbox], check)
        self.uncertain = False
        return result

    def send(self, service, path, payload, check):
        route, mutating = _ROUTES[service, path]
        method = 'GET' if payload is None else 'POST'
        args = ['task', 'send', self.sandbox, '--service', service, '--method', method,
                '--path', path, '--timeout', str(self.timeout)]
        if payload is not None:
            args += ['--json', json.dumps(payload, ensure_ascii=False, separators=(',', ':'))]
        response = self._request(args, check)
        code, body = response.get('status_code'), response.get('body')
        _require(response.get('service') == service and response.get('method') == method
                 and response.get('route') == route and response.get('mutating') is mutating
                 and response.get('path') == path and type(code) is int and 200 <= code < 300
                 and type(body) is dict, 'unexpected service response or HTTP error')
        # Only mark a mutation settled after the service-specific receipt is validated.
        return body

    def terminate(self, status, check):
        self._guard(check)
        self.uncertain = True
        response = self.cli(['task', 'session', 'terminate', self.sandbox, '--status', status], checkpoint=check)
        self._status(response, status)
        self.active = self.uncertain = False


def _point(x, y):
    return {'point': {'space': 'capture_px', 'x': x, 'y': y}}


class _Computer:
    def __init__(self, session, actions, urls, recipes):
        self.session, self.actions, self.urls, self.recipes = session, actions, urls, recipes
        self.local_id = uuid4().hex
        self.latest = self.browser = None
        self.failed = self.closed = False

    def _browser(self, path, payload, field, expected, check):
        body = self.session.send('browser', path, payload, check)
        value = body.get(field)
        _require(isinstance(value, expected) and not body.get('error'), 'invalid browser receipt')
        if field == 'session_id':
            _require(re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', value), 'invalid browser session')
        self.session.uncertain = False
        return value

    def _navigate(self, url, check):
        _require(url in self.urls, 'navigation URL is not enabled')
        if self.browser is None:
            count = self.session.send('browser', '/session/count', None, check)
            self.session.uncertain = False
            used, limit = count.get('active_sessions'), count.get('max_sessions')
            _require(type(used) is int and type(limit) is int and 0 <= used < limit,
                     'no free browser session')
            self.browser = self._browser('/session/initiate', {}, 'session_id', str, check)
        self._browser('/navigation/go_to_url', {'session_id': self.browser, 'url': url},
                      'result', str, check)

    def _terminal(self, name, check):
        _require(name in self.recipes, 'terminal recipe is not enabled')
        command = self.recipes[name]
        reply = self.session.send('terminal', '/command/execute',
                                  {'command': command, 'timeout': max(1, self.session.timeout - 1)}, check)
        success, code, output = reply.get('success'), reply.get('return_code'), reply.get('output')
        _require(type(code) is int and 0 <= code < 2**32 and success is (code == 0)
                 and type(output) is str and not (success and reply.get('error')), 'invalid terminal receipt')
        self.session.uncertain = False
        self.failed |= not success
        return {'recipe': name, 'success': success, 'returnCode': code,
                'output': output[:4000], 'truncated': len(output) > 4000}

    def _desktop(self, spec, state, check):
        kind = spec['action']
        width, height = state['width'], state['height']
        if kind == 'point':
            _require(state['image'] and spec['x'] < width and spec['y'] < height,
                     'point outside captured image')
            action = {'action': 'click', 'target': _point(spec['x'], spec['y'])}
        elif kind == 'scroll':
            _require(spec['deltaX'] or spec['deltaY'], 'empty scroll')
            # Chaos follows the browser convention (+Y down). NOCA's visual
            # controller uses wheel deltas (+Y up, +X right).
            action = {'action': 'scroll_delta', 'target': _point(width // 2, height // 2),
                      'delta_x': spec['deltaX'], 'delta_y': -spec['deltaY']}
        else:
            _require(spec['ref'] == state['focus'], 'stale focus')
            if kind == 'input':
                _require(len(spec['text']) <= 4096, 'text exceeds 4096 characters')
                action = {'action': 'type_text', 'text': spec['text']}
            else:
                _require(len(spec['key']) <= 64, 'key exceeds 64 characters')
                action = {'action': 'key_press', 'key': spec['key']}
            action['target'] = {'focused': True}
        body = self.session.send('computer', '/actions', {
            'state_id': state['token'], 'idempotency_key': uuid4().hex, 'actions': [action],
            'deadline_ms': max(100, (self.session.timeout - 1) * 1000)}, check)
        data = body.get('data')
        results = data.get('results') if type(data) is dict else None
        _require(body.get('ok') is True and type(results) is list and len(results) == 1
                 and type(results[0]) is dict, 'missing desktop action receipt')
        row = results[0]
        _require(type(row.get('index')) is int and row['index'] == 0 and row.get('dispatched') is True
                 and not row.get('error') and type(row.get('execution')) is dict
                 and row['execution'].get('status') == 'dispatched' and type(row.get('cleanup')) is dict
                 and row['cleanup'].get('status') in ('not_needed', 'completed'),
                 'desktop input or cleanup unconfirmed')
        self.session.uncertain = False

    def _capture(self, image, check):
        url = title = text = ''
        if self.browser is not None:
            page = self._browser('/state/get_current_state', {'session_id': self.browser}, 'result', dict, check)
            url, title = page.get('url'), page.get('title')
            text = page.get('interactive_elements', '')
            _require(type(title) is str and type(text) is str, 'invalid page state')
            parsed = urlsplit(validate_url(url))
            url = parsed._replace(query='', fragment='').geturl()
        view = self.session.view(check)
        width, height, token = view.get('width'), view.get('height'), view.get('state_id')
        _require(type(width) is int and type(height) is int and type(token) is str
                 and re.fullmatch(r'state_[A-Za-z0-9_-]{4,122}', token)
                 and view.get('media_type') == 'image/png' and type(view.get('screenshot')) is str,
                 'invalid screenshot header')
        try:
            raw = base64.b64decode(view['screenshot'], validate=True)
        except (binascii.Error, ValueError):
            raise RuntimeError('NOCA Lite: invalid screenshot encoding') from None
        _require(24 <= len(raw) <= MAX_IMAGE_BYTES and raw[:8] == b'\x89PNG\r\n\x1a\n'
                 and (width, height) == (int.from_bytes(raw[16:20], 'big'), int.from_bytes(raw[20:24], 'big')),
                 'screenshot dimensions do not match')
        seq = self.session.seq
        focus = 'focus-' + str(seq)
        targets = [{'ref': focus, 'tag': 'focus', 'text': 'Current keyboard focus', 'bbox': None}]
        packet = {'sessionId': self.local_id, 'controlEpoch': 1, 'snapshotId': seq,
                  'viewport': {'width': width, 'height': height}, 'cursor': None,
                  'url': url, 'title': title[:2000], 'snapshot': text[:12000],
                  'targets': targets if 'input' in self.actions or 'press' in self.actions else [],
                  'truncated': {'text': len(text) > 12000 or len(title) > 2000, 'targets': False}}
        if image:
            packet['_images'] = prepare_computer_image(raw, 'image/png', checkpoint=check)
        else:
            _decode_image(raw, 'image/png').close()
        self.latest = {'identity': [self.local_id, 1, seq], 'token': token, 'width': width,
                       'height': height, 'image': image, 'focus': focus}
        return packet

    def call(self, command, *, checkpoint):
        _require(not self.closed and not self.session.uncertain, 'computer unavailable')
        state, self.latest = self.latest, None
        try:
            checkpoint()
            if command['action'] == 'observe':
                return self._capture(command['image'], checkpoint)
            _require(state and command.get('_observation') == state['identity'], 'stale observation')
            private = {'_observation', '_capture', 'image', 'sessionId', 'controlEpoch', 'snapshotId'}
            spec = validate_action({k: v for k, v in command.items() if k not in private}, registered=True)
            kind = spec['action']
            _require(kind in self.actions, 'action unavailable')
            receipt = None
            if kind == 'terminal':
                receipt = self._terminal(spec['recipe'], checkpoint)
            elif kind == 'navigate':
                self._navigate(spec['url'], checkpoint)
            else:
                self._desktop(spec, state, checkpoint)
            packet = self._capture(True, checkpoint)
            if receipt is not None:
                packet['terminal'] = receipt
            return packet
        except BaseException:
            self.failed = True
            raise

    def close(self):
        if self.closed:
            _require(not self.session.active and not self.session.uncertain,
                     'retirement unconfirmed, inspect the target')
            return
        self.closed = True
        _require(not self.session.uncertain, 'unconfirmed request, inspect the target')
        if self.session.active:
            # Release only owned sessions, even if the originating task was cancelled.
            def check():
                pass
            if self.browser is not None:
                self._browser('/session/cleanup', {'session_id': self.browser}, 'result', str, check)
            self.session.terminate('failed' if self.failed else 'succeeded', check)
