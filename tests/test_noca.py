"""Protocol and language tests with no real NOCA, external API or VM."""
import base64
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Framework, Registry, Settings, load_computer_registry, noca_computer
from chaos.computer_adapters import validate_computer_packet
from chaos.computer_schema import validate_action, validate_observed_action
from chaos.ide_language import analyze
from chaos.language import LanguageError
from chaos.noca_cli import NocaCLI
from test_session_integration import NativeFixture


EXAMPLE = (Path(__file__).resolve().parents[1] / 'examples/noca-fleet.chaos').read_text()
PIL = importlib.util.find_spec('PIL')
CONFIG = dict(name='lab', vm='vm-lab', sandbox='box-lab', executable='/opt/host-tools/noca')
URL = 'https://example.org/'


class Lite:
    def __init__(self):
        from PIL import Image
        stream = io.BytesIO()
        with Image.new('RGB', (24, 12), '#3399aa') as image:
            image.save(stream, 'PNG')
        self.image = base64.b64encode(stream.getvalue()).decode()
        self.boxes, self.sent, self.calls = {}, [], []
        self.view = {}
        self.http = 200
        self.execution = 'dispatched'
        self.cleanup = 'completed'
        self.capacity = 2
        self.output, self.code = 'ready', 0

    def __call__(self, args, *, checkpoint):
        checkpoint()
        self.calls.append(args)
        assert '--force' not in args
        if args[0] == 'sandbox':
            assert args[1] == 'status' and args[-2:] == ['--output', 'json']
            name = args[2]
            box = self.boxes.setdefault(name, dict(vm='vm-' + name[4:], requests=[], interface='lite'))
            return {'sandbox': dict(id=name, linked_vm=box['vm'], state='ready',
                                    interface=box['interface'], agent_runtime='native')}
        assert args[0] == 'task'
        session = args[1] == 'session'
        name = args[3 if session else 2]
        box = self.boxes[name]
        requests = box['requests']
        def option(key):
            return args[args.index(key) + 1]
        if session:
            if args[2] == 'start':
                assert 'session_id' not in box
                box.update(session_id=option('--session-id'), status='running')
            elif args[2] == 'terminate':
                box.update(status=option('--status'))
            else:
                assert args[2] == 'status' and option('--limit') == '1'
            return dict(session_id=box['session_id'], status=box['status'],
                        request_count=len(requests), requests=requests[-1:])
        seq = 10 + len(requests)
        requests.append(dict(seq=seq))
        result = dict(session_id=box['session_id'], seq=seq)
        if args[1] == 'view':
            result.update(width=24, height=12, media_type='image/png', screenshot=self.image,
                          state_id='state_test_' + str(seq), path='/private/frame')
            return {**result, **self.view}
        assert args[1] == 'send'
        method, service, path = option('--method'), option('--service'), option('--path')
        body = json.loads(option('--json')) if '--json' in args else None
        self.sent.append((service, path, body))
        if service == 'browser':
            if path == '/session/count':
                assert method == 'GET' and body is None
                reply = dict(active_sessions=1, max_sessions=self.capacity)
            elif path == '/session/initiate':
                assert body == {}
                reply = dict(session_id='private-page')
            else:
                assert body['session_id'] == 'private-page'
                if path == '/navigation/go_to_url':
                    assert body['url'] == URL
                    reply = dict(result='OK')
                elif path == '/state/get_current_state':
                    reply = dict(result=dict(title='Example Domain', url=URL + '?private=1#frag',
                                             interactive_elements='[1] More information'))
                else:
                    assert path == '/session/cleanup'
                    reply = dict(result='closed')
        elif service == 'terminal':
            assert path == '/command/execute' and 0 < body['timeout'] < int(option('--timeout'))
            reply = dict(success=self.code == 0, return_code=self.code, output=self.output,
                         working_directory='/private/dir')
        else:
            assert (service, path) == ('computer', '/actions')
            reply = dict(ok=True, data=dict(results=[dict(index=0, dispatched=True,
                         execution=dict(status=self.execution), cleanup=dict(status=self.cleanup))]))
        route = {'/actions':'actions','/command/execute':'command_execute',
                 '/session/count':'session_count','/session/initiate':'session_create',
                 '/session/cleanup':'session_cleanup','/navigation/go_to_url':'navigate',
                 '/state/get_current_state':'current_state'}[path]
        return {**result, 'service': service, 'method': method, 'path': path,
                'route':service + '.' + route, 'mutating':route not in ('session_count','current_state'),
                'status_code': self.http, 'body': reply}


class BindingTests(unittest.TestCase):
    def test_cold_atomic_mixed_registry_and_private_host_fields(self):
        registry = Registry()
        mobile = dict(name='phone', device='fixture-device', endpoint='http://127.0.0.1:8765/mcp')
        row = dict(CONFIG, transport='noca-lite')
        with patch.object(NocaCLI, '__call__', side_effect=AssertionError('not cold')), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bindings.json'
            for invalid in (dict(executable='noca'), dict(sandbox='-x'), dict(vm='a/b'), dict(desktop=1),
                            dict(recipes={'a':' '}), dict(recipes={'bad key':'date'}), dict(timeout=True),
                            dict(urls=['file:///tmp/a']), dict(urls=['https://u:p@example.org']),
                            dict(resource_id='alias'), dict(api_key='private'), dict(urls=[URL, URL]),
                            dict(desktop=['terminal']), dict(desktop=['scroll','scroll'])):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    path.write_text(json.dumps({'computers':[mobile, {**row, **invalid}]}))
                    load_computer_registry(path, registry)
                self.assertFalse(registry.computer_snapshot())
            path.write_text(json.dumps({'computers':[mobile, row]}))
            specs = load_computer_registry(path, registry).computer_snapshot()
            self.assertEqual(set(specs), {'phone','lab'})
            self.assertEqual(specs['lab'].describe()['actions'], [])
            specs['lab'].factory(None).close()
            alias = noca_computer(**{**CONFIG,'name':'other','sandbox':'other'}, recipes={'probe':'printf ready'})
            self.assertEqual(alias.resource_id, specs['lab'].resource_id)
            for private in ('vm-lab', 'host-tools', 'probe', 'printf ready'):
                self.assertNotIn(private, str(alias.describe()))

    def test_registered_actions_are_closed_and_grounded(self):
        point = dict(action='point', x=3, y=4)
        terminal = dict(action='terminal', recipe='demo')
        for a in (point, terminal):
            with self.assertRaises(LanguageError):
                validate_action(a)
        for a in (dict(point, x=True), dict(point, y=-1), dict(point, x=16384),
                  dict(terminal, command='extra'), dict(terminal, recipe='invalid input')):
            with self.assertRaises(LanguageError):
                validate_action(a, registered=True)
        obs = dict(viewport=dict(width=4,height=5), image={'preview':{}}, actions=['point'])
        validate_observed_action(point, obs)
        for invalid in (dict(obs, image=None), dict(obs, actions=[]), dict(obs, viewport=dict(width=3,height=5))):
            with self.assertRaises(LanguageError):
                validate_observed_action(point, invalid)


@unittest.skipUnless(PIL, 'optional Pillow dependency unavailable')
class DriverTests(unittest.TestCase):
    def setUp(self):
        self.fake = Lite()
        mock = patch.object(NocaCLI, '__call__', self.fake)
        mock.start()
        self.addCleanup(mock.stop)

    def open(self, **options):
        self.driver = noca_computer(**CONFIG, **options).factory(None)
        return self.observe()

    def observe(self, image=True):
        return self.driver.call(dict(action='observe',image=image), checkpoint=lambda:None)

    def act(self, before, action, **spec):
        identity = [before[k] for k in ('sessionId','controlEpoch','snapshotId')]
        return self.driver.call(dict(action=action, _observation=identity, **spec), checkpoint=lambda:None)

    def test_desktop_physical_state_and_one_shot_focus(self):
        packet = self.open(desktop=True)
        self.assertIsNone(packet['cursor'])
        for kind, spec in [('point',dict(x=23,y=11)), ('press',dict(key='Enter')),
                           ('input',dict(text='sample')), ('scroll',dict(deltaX=20,deltaY=0))]:
            if kind in ('press','input'):
                spec['ref'] = packet['targets'][0]['ref']
            after = self.act(packet,kind,**spec)
            validate_computer_packet(after,previous=packet)
            self.assertEqual(self.fake.sent[-1][2]['state_id'], 'state_test_' + str(packet['snapshotId']))
            packet = after
        actions = [s[2]['actions'][0] for s in self.fake.sent]
        self.assertEqual(actions[0]['target']['point'],dict(space='capture_px',x=23,y=11))
        self.assertEqual(actions[1]['target'],{'focused':True})
        self.assertEqual(actions[2]['action'],'type_text')
        self.assertEqual(actions[3]['target']['point']['x'],12)
        self.assertEqual(len({s[2]['idempotency_key'] for s in self.fake.sent}),4)
        self.observe()
        with self.assertRaisesRegex(RuntimeError,'stale'):
            self.act(packet,'point',x=0,y=0)
        self.assertEqual(len(self.fake.sent),4)
        self.driver.close()

    def test_recipe_exit_is_evidence_and_never_interpolates(self):
        commands = {'probe':'printf ready'}
        first = self.open(recipes=commands)
        commands['probe'] = 'other'
        self.fake.code, self.fake.output = 7, 'a'*4010
        after = self.act(first,'terminal',recipe='probe')
        self.assertEqual(self.fake.sent[0][2]['command'],'printf ready')
        terminal = validate_computer_packet(after)['terminal']
        self.assertEqual(terminal,dict(recipe='probe',returnCode=7,output='a'*4000,truncated=True,success=False))
        for bad in (dict(success=True),dict(returnCode=False),dict(output='a'*4001),dict(command='foreign')):
            with self.assertRaises(ValueError):
                validate_computer_packet(dict(after,terminal={**terminal,**bad}))
        with self.assertRaisesRegex(RuntimeError,'not enabled'):
            self.act(after,'terminal',recipe='unlisted')
        self.assertEqual(len(self.fake.sent),1)
        self.driver.close()
        self.assertEqual(self.fake.boxes['box-lab']['status'],'failed')

    def test_read_only_and_invalid_targets(self):
        before = self.open()
        with self.assertRaisesRegex(RuntimeError,'unavailable'):
            self.act(before,'point',x=0,y=0)
        self.driver.close()
        self.assertEqual(self.fake.sent,[])
        self.fake.boxes.clear()
        self.fake.boxes['box-lab'] = dict(vm='other', requests=[], interface='lite')
        with self.assertRaisesRegex(RuntimeError,'configured VM'):
            self.open(desktop=True)
        self.assertNotIn('session_id',self.fake.boxes['box-lab'])

    def test_changed_owner_never_sends_or_terminates(self):
        for change in (dict(session_id='another'),dict(vm='changed'),dict(requests=[dict(seq=111)])):
            self.fake.boxes.clear()
            packet = self.open(desktop=True)
            self.fake.boxes['box-lab'].update(change)
            with self.assertRaises(RuntimeError):
                self.act(packet,'point',x=1,y=1)
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    self.driver.close()
            self.assertEqual(self.fake.boxes['box-lab']['status'],'running')
        self.assertFalse(self.fake.sent)

    def test_lost_start_reply_never_restarts_or_terminates_by_name(self):
        calls = []
        def lost(args, *, checkpoint):
            calls.append(args)
            result = self.fake(args,checkpoint=checkpoint)
            if args[:3] == ['task','session','start']:
                raise RuntimeError('reply lost')
            return result
        with patch.object(NocaCLI, '__call__', side_effect=lost):
            with self.assertRaisesRegex(RuntimeError,'reply lost'):
                self.open()
            with self.assertRaises(RuntimeError):
                self.observe()
            for _ in range(2):
                with self.assertRaises(RuntimeError):
                    self.driver.close()
        self.assertEqual(len(calls),2)
        self.assertEqual(self.fake.boxes['box-lab']['status'],'running')

    def test_ambiguous_input_is_journaled_and_quarantines_vm_alias(self):
        self.fake.cleanup = 'partial'
        registry = Registry()
        for name in ('lab', 'same'):
            registry.register_computer(noca_computer(**{**CONFIG,'name':name},desktop=['point']))
        app = Framework(registry=registry,settings=Settings(':memory:'))
        self.addCleanup(app.close)
        action = '''let c=await computer_attach("lab");
                    let frame=await computer_observe(c);
                    let proposal=computer_action(frame,{action:"point",x:3,y:4});
                    await c(proposal)'''
        project = app.create_project('first',source=action,capabilities=['computer.control'])
        self.assertEqual(app.start('first',project['version'],None).wait(8)['status'],'failed')
        rows = app.computer_history('first')['items']
        self.assertEqual([r['status'] for r in rows if r['kind']=='action'],['uncertain'])
        alias = 'try {await computer_attach("same");false} catch e {e.code}'
        second = app.create_project('again',source=alias,capabilities=['computer.control'])
        self.assertEqual(app.start('again',second['version'],None).result(8),'computer_busy')
        self.assertEqual(len(self.fake.sent),1)
        self.assertEqual(self.fake.boxes['box-lab']['status'],'running')

    def test_uncertain_dispatch_does_not_repeat_or_terminate(self):
        for attr, invalid in [('http',503),('execution','unknown'),('cleanup','partial')]:
            self.fake.boxes.clear()
            before = self.open(desktop=True)
            previous = getattr(self.fake,attr)
            setattr(self.fake,attr,invalid)
            count = len(self.fake.sent)
            with self.assertRaises(RuntimeError):
                self.act(before,'point',x=1,y=1)
            with self.assertRaises(RuntimeError):
                self.observe()
            with self.assertRaises(RuntimeError):
                self.driver.close()
            self.assertEqual(len(self.fake.sent),count+1)
            setattr(self.fake,attr,previous)

    def test_bad_screenshot_or_stale_sequence(self):
        for view in (dict(state_id=None),dict(seq=1),dict(screenshot='invalid'),dict(width=1),
                     dict(session_id='other'),dict(media_type='image/jpeg')):
            self.fake.boxes.clear()
            self.open()
            self.fake.view = view
            with self.assertRaises(RuntimeError):
                self.observe(False)
            self.fake.view = {}

    def test_no_navigation_off_list_or_eviction(self):
        packet = self.open(urls=[URL])
        with self.assertRaisesRegex(RuntimeError,'not enabled'):
            self.act(packet,'navigate',url=URL+'other')
        self.assertFalse(self.fake.sent)
        self.fake.capacity = 1
        with self.assertRaisesRegex(RuntimeError,'no free'):
            self.act(self.observe(),'navigate',url=URL)
        self.assertEqual([s[1] for s in self.fake.sent],['/session/count'])
        self.driver.close()

    def run_example(self, review, settings):
        registry = Registry()
        for name in ('web','build'):
            spec = noca_computer(name,'box-'+name,'vm-'+name,CONFIG['executable'],
                                 urls=[URL] if name=='web' else [], recipes={'probe':'printf ready'} if name=='build' else {})
            registry.register_computer(spec)
        app = Framework(registry=registry,settings=settings)
        self.addCleanup(app.close)
        project = app.create_project('lab', source=EXAMPLE, capabilities=['computer.control'])
        return app.start('lab',project['version'],{'review':review}).result(15)

    def test_fleet_example_navigation_and_cleanup(self):
        self.assertEqual(analyze(EXAMPLE)['diagnostics'],[])
        result = self.run_example(False, Settings(':memory:'))
        self.assertTrue(result['build']['accepted'])
        self.assertTrue(result['web']['accepted'])
        self.assertEqual(result['web']['result']['url'],URL)
        self.assertEqual([s[1] for s in self.fake.sent if s[0]=='browser'],
                         ['/session/count','/session/initiate','/navigation/go_to_url',
                          '/state/get_current_state','/session/cleanup'])
        self.assertTrue(all(box['status']=='succeeded' for box in self.fake.boxes.values()))

    @unittest.skipUnless(importlib.util.find_spec('openai'), 'optional OpenAI client unavailable')
    def test_vision_policy_over_local_http_can_decline_without_target_input(self):
        def respond(body):
            entry = next(m for m in body['messages'] if m['role']=='user')
            text = json.loads(entry['content'][0]['text'])
            return {'role':'assistant','content':json.dumps(text['observation']['binding']=='web')}
        model = NativeFixture(respond)
        self.addCleanup(model.close)
        result = self.run_example(True, model.settings)
        self.assertTrue(result['web']['accepted'])
        self.assertFalse(result['build']['accepted'])
        self.assertFalse(result['build']['result']['ran'])
        self.assertNotIn('terminal',[s[0] for s in self.fake.sent])
        self.assertEqual(len(model.requests),2)
        for body in model.requests:
            data = next(m for m in body['messages'] if m['role']=='user')['content']
            self.assertTrue(data[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
            self.assertNotIn('printf ready',json.dumps(data))

    @unittest.skipUnless(importlib.util.find_spec('openai'), 'optional OpenAI client unavailable')
    def test_report_reader_reobserves_and_stops_at_budget(self):
        source = (Path(__file__).resolve().parents[1] / 'examples/noca-reader.chaos').read_text()
        self.assertEqual(analyze(source)['diagnostics'], [])
        for replies, expected in [([True, 'R42'], True), ([True] * 3, False),
                                  (['wrong'], False), ([{'action':'point','x':1,'y':2}], False)]:
            with self.subTest(replies=replies):
                self.fake.boxes.clear()
                self.fake.sent.clear()
                responses = iter(replies)
                snapshots = []
                def respond(body):
                    user = next(m for m in body['messages'] if m['role'] == 'user')
                    request = json.loads(user['content'][0]['text'])
                    snapshots.append(request['observation']['snapshotId'])
                    return {'role':'assistant','content':json.dumps(next(responses))}
                model = NativeFixture(respond)
                self.addCleanup(model.close)
                registry = Registry()
                registry.register_computer(noca_computer(**CONFIG, desktop=['scroll']))
                app = Framework(registry=registry,settings=model.settings)
                self.addCleanup(app.close)
                project = app.create_project('lab',source=source,capabilities=['computer.control'])
                jobs = {'lab':{'question':'Read the sample ID', 'expected':'R42'}}
                result = app.start('lab',project['version'],jobs).result(15)['lab']
                self.assertEqual(result['accepted'],expected)
                self.assertEqual(result['result']['pages'],len(replies))
                self.assertEqual(snapshots,[10,12,14][:len(replies)])
                self.assertEqual(len(self.fake.sent),len(replies)-1)
                for service, path, body in self.fake.sent:
                    self.assertEqual(body['actions'][0]['action'],'scroll_delta')
                    self.assertEqual(body['actions'][0]['delta_y'],-360)
                self.assertNotIn('R42',json.dumps(model.requests))
