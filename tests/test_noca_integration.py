"""Offline CLI to CLI test. No desktop, VM, network or real command is used."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROGRAM = '''
import "std/fleet" as Fleet;

async fn work(machine: Computer, job) {
  let before = await computer_observe(machine, true);
  let action = computer_action(before, job);
  let after = observation_info(await computer_act(machine, action));
  if job.action == "terminal" {
    after.terminal
  } else {
    {action: after.receipt.action, width: after.image.preview.width,
     refreshed: after.snapshotId > observation_info(before).snapshotId}
  }
}

fn check(job, evidence) {
  if job.action == "terminal" {
    evidence.success && evidence.returnCode == 0 && evidence.output == "ready"
  } else {
    evidence.refreshed && evidence.width == 32
  }
}

await Fleet.run({desk: {action: "point", x: 9, y: 5},
                 build: {action: "terminal", recipe: "probe"}}, work, check, stream = true)
'''


# One process per NOCA v0.0.2 Lite command. Each sandbox owns its own state
# file. A successful paired send proves both workers were live simultaneously.
STAND_IN = r'''
import base64, json, sys, time
from pathlib import Path

args = sys.argv[1:]
assert '--force' not in args
if '--output' in args:
    i = args.index('--output')
    assert args[i+1] == 'json'
    del args[i:i+2]
cmd = args.pop(0)
verb = args.pop(0)
if verb == 'session':
    verb = args.pop(0)
name = args.pop(0)
assert name in ('host-desk', 'host-build')
other = 'host-build' if name == 'host-desk' else 'host-desk'
path = Path(name + '.json')
state = json.loads(path.read_text()) if path.exists() else dict(status='new', requests=[], calls=[])
state['calls'].append(verb)

def option(key, default=None):
    return args[args.index(key)+1] if key in args else default

if cmd == 'sandbox':
    assert verb == 'status'
    reply = dict(sandbox=dict(id=name, name=name, state='ready', interface='lite',
                              agent_runtime='native', linked_vm='vm-' + name))
elif verb in ('start', 'status', 'terminate'):
    assert cmd == 'task'
    if verb == 'start':
        assert state['status'] == 'new'
        state.update(status='running', session_id=option('--session-id', 'private-' + name))
    else:
        assert state['status'] == 'running'
        assert option('--session-id', state['session_id']) == state['session_id']
    if verb == 'terminate':
        state['status'] = option('--status', 'succeeded')
    reply = dict(session_id=state['session_id'], status=state['status'],
                 request_count=len(state['requests']), error_count=0, artifacts_dir='/private/artifacts')
    if verb == 'status':
        reply['requests'] = state['requests'][-int(option('--limit', '20')):]
else:
    assert cmd == 'task' and state['status'] == 'running'
    seq = len(state['requests']) + 1
    reply = dict(session_id=state['session_id'], seq=seq)
    if verb == 'view':
        service, route, method = 'computer', '/screenshot/', 'GET'
        state['frame'] = 'state_' + name + '-' + str(seq)
        reply.update(state_id=state['frame'], width=32, height=16, media_type='image/png',
                     screenshot=base64.b64encode(Path('frame.png').read_bytes()).decode(),
                     path='/private/artifacts/' + str(seq) + '.png')
    else:
        assert verb == 'send' and option('--method') == 'POST'
        service, route, method = option('--service'), option('--path'), 'POST'
        request = json.loads(option('--json'))
        if name == 'host-desk':
            assert (service, route) == ('computer', '/actions')
            assert request['state_id'] == state['frame']
            click, = request['actions']
            assert click['action'] == 'click'
            assert click['target']['point'] == dict(space='capture_px', x=9, y=5)
            result = dict(index=0, admitted=True, grounded=True, dispatched=True,
                          execution=dict(status='dispatched'), cleanup=dict(status='not_needed'))
            response = dict(ok=True, data=dict(results=[result]), warnings=[], request_id='req_click')
            action = 'computer.actions'
        else:
            assert (service, route) == ('terminal', '/command/execute')
            assert request['command'] == 'printf private-recipe-marker'
            response = dict(success=True, return_code=0, output='ready', error=None,
                            working_directory='/private/working')
            action = 'terminal.command_execute'
        Path(name + '.sending').touch()
        deadline = time.monotonic()+5
        while not Path(other + '.sending').exists():
            assert time.monotonic() < deadline, 'targets did not run concurrently'
            time.sleep(0.01)
        reply.update(service=service, route=action, path=route, method=method,
                     mutating=True, status_code=200, body=response, headers={})
    state['requests'].append(dict(seq=seq, service=service, path=route, method=method,
                                  error=None, status_code=200))
path.write_text(json.dumps(state))
print(json.dumps(reply))
'''


@unittest.skipUnless(os.name == 'posix', 'NOCA CLI requires macOS or Linux')
@unittest.skipUnless(importlib.util.find_spec('PIL'), 'optional Pillow image dependency unavailable')
class NocaIntegration(unittest.TestCase):
    def test_real_chaos_cli_stream_two_lite_sessions_and_private_recipes(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            host = root / 'host tools'
            host.mkdir()
            binary = host / 'noca-fixture'
            binary.write_text('#!' + sys.executable + ' -S\n' + STAND_IN, encoding='utf-8')
            binary.chmod(0o700)
            with Image.new('RGB', (32, 16), (16, 48, 72)) as image:
                image.save(host / 'frame.png')
            bindings = [
                dict(transport='noca-lite', executable=str(binary), timeout=15,
                     name=name, sandbox='host-'+name, vm='vm-host-'+name,
                     desktop=name == 'desk', urls=[],
                     recipes={'probe':'printf private-recipe-marker'} if name == 'build' else {})
                for name in ('desk', 'build')]
            config = host / 'bindings.json'
            config.write_text(json.dumps({'computers':bindings}), encoding='utf-8')
            project = root / 'project'
            project.mkdir()
            (project / 'main.chaos').write_text(PROGRAM, encoding='utf-8')
            env = dict(HOME=str(root), PATH=os.defpath, CHAOS_PYTHON=sys.executable,
                       CHAOS_CONFIG=str(root / 'settings.json'), PYTHONDONTWRITEBYTECODE='1',
                       PYTHONNOUSERSITE='1')
            command = [str(ROOT / 'bin/chaos'), 'run', 'main.chaos', '--stream', '--computers', str(config)]
            def run(*extra):
                return subprocess.run([*command, *extra], cwd=project, env=env,
                                      capture_output=True, text=True, timeout=45)

            denied = run()
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn('computer.control', denied.stdout + denied.stderr)
            self.assertFalse(list(host.glob('host-*.json')))

            allowed = run('--capability', 'computer.control')
            for marker in ('private-recipe-marker', '/private/artifacts', '/private/working',
                           str(host), 'host-desk', 'host-build'):
                self.assertNotIn(marker, allowed.stdout + allowed.stderr)
            self.assertEqual(allowed.returncode, 0, allowed.stderr[-600:])
            rows = [json.loads(line) for line in allowed.stdout.splitlines()]
            self.assertEqual(rows[-1]['type'], 'run.result')
            self.assertTrue(all(row['run_id'] == rows[-1]['runId'] for row in rows[:-1]))
            progress = [row['payload']['data'] for row in rows if row['type'] == 'bot.progress']
            self.assertEqual(progress, [dict(binding=name, stage=stage)
                                        for stage in ('attached', 'accepted') for name in ('desk', 'build')])
            self.assertEqual(rows[-1]['output'], {
                'desk': {'accepted':True, 'result':dict(action='point', width=32, refreshed=True)},
                'build': {'accepted':True, 'result':dict(recipe='probe', success=True, returnCode=0,
                                                        output='ready', truncated=False)}})
            for name in ('host-desk', 'host-build'):
                state = json.loads((host / (name + '.json')).read_text())
                self.assertNotIn(state['session_id'], allowed.stdout + allowed.stderr)
                self.assertEqual(state['status'], 'succeeded')
                self.assertEqual(state['calls'].count('start'), 1)
                self.assertEqual(state['calls'].count('terminate'), 1)
                self.assertEqual(state['calls'][-1], 'terminate')
                self.assertEqual(state['calls'].count('send'), 1)
                self.assertEqual([row['method'] for row in state['requests']], ['GET', 'POST', 'GET'])
