"""Exercise a sensorimotor controller on the real scheduler and an in-memory rig."""
from pathlib import Path
import tempfile
import unittest

from chaos import Final, Framework, ProviderSpec, Registry, Settings
from tests.test_process_integration import definition, wait_for
from tests.test_robot_values import host, run


CIRCUIT = 'import "std/circuit" as C;\n'
START = '''
let profile = {axis:{minimum:-4, maximum:4, unit:"grid"}};
let start = C.create("trial", profile, {axis:4}, [2], {updates:0}, ttl=1);
'''
PROCESS = CIRCUIT + '''
fn limit(view) { [-2, 2] }
fn correct(view) { {axis:0} }
fn predict(cmd) { [cmd.observation[0] + cmd.action.axis] }
fn simulate(cmd) {
  {id:cmd.id, executed:cmd.action, observation:[cmd.observation[0] + cmd.action.axis / 2],
   reward:cmd.action.axis, done:cmd.id[2] == 2}
}
fn adapt(info) {
  {updates:info.memory.updates+1, last:info.evidence.id, residual:info.evidence.residual}
}
let advance = C.controller({axis:limit}, correct, predict, simulate, adapt);
async fn step(ctx) {
  let state = if ctx.input == null { ctx.state } else { C.adopt(ctx.state, ctx.input) };
  await advance(set(ctx, "state", state))
}
export {step};
'''


class CircuitIntegration(unittest.TestCase):
    def test_process_reopens_waiting_and_adopts_one_new_message(self):
        initial = Framework.evaluate(CIRCUIT + START + 'start')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'circuit.sqlite3'
            with Framework(path, settings=Settings(':memory:')) as app:
                app.create_project('p', source='throw "unexpected entry"',
                                   files={'dot.chaos': PROCESS}, capabilities=['process.manage'])
                app.create_process('p', 1, 'dot', definition(), state=initial)
                first = wait_for(app, timeout=10)
                self.assertEqual(first['status'], 'waiting')
                self.assertEqual(first['state']['observation'], [3])
                self.assertEqual(first['state']['memory'], {
                    'updates': 1, 'last': ['trial', 0, 1], 'residual': [-1]})
                self.assertEqual(first['output']['decision']['limited'], ['axis'])
                self.assertEqual(first['output']['receipt']['executed'], {'axis': 2})

            with Framework(path, settings=Settings(':memory:')) as app:
                restored = app.get_process('p', 'dot')
                self.assertEqual(restored['state'], first['state'])
                self.assertEqual(restored['status'], 'waiting')
                draft = Framework.evaluate(CIRCUIT + '''
                    await C.plan(input, fn(brief) { {axis:1 - brief.observation[0]} }, 1)
                ''', {'input': restored['state']})
                app.send_process('p', 'dot', draft, message_id='second')
                last = wait_for(app, predicate=lambda p: p['turn'] == 2, timeout=10)
                self.assertEqual(last['status'], 'completed')
                self.assertEqual(last['state']['observation'], [2])
                self.assertEqual(last['state']['memory'], {
                    'updates': 2, 'last': ['trial', 1, 2], 'residual': [1]})
                self.assertEqual(last['output']['before'], first['state']['observation'])
                self.assertEqual(last['output']['receipt']['executed'], {'axis': -2})
                retry = app.send_process('p', 'dot', draft, message_id='second')
                self.assertEqual(retry['status'], 'consumed')
                self.assertEqual(app.get_process('p', 'dot')['turn'], 2)

    def test_registered_agent_can_plan_directly_with_a_restricted_view(self):
        seen = []

        def propose(request, context):
            seen.append(request.input)
            return Final({'axis': -request.input['observation'][0]})

        registry = Registry()
        registry.register_provider(ProviderSpec('fixture.plan', propose))
        source = CIRCUIT + START + '''
            agent planner { provider:"fixture.plan", tools:[] }
            C.adopt(start, await C.plan(start, planner, 3))
        '''
        with Framework(':memory:', registry=registry, settings=Settings(':memory:')) as app:
            app.create_project('p', source=source, capabilities=[])
            state = app.start('p', 1, None, mode='source').result(10)
        self.assertEqual(seen, [{'turn': 0, 'revision': 0, 'observation': [2], 'intent': {'axis': 4}}])
        self.assertEqual(state['intent'], {'axis': -2})
        self.assertEqual((state['revision'], state['expires']), (1, 3))
        self.assertEqual(state['memory'], {'updates': 0})

    def test_local_review_requires_explicit_projection_to_intent(self):
        source = CIRCUIT + START + '''
            agent reviewer { provider:"local", mode:"review", tools:[] }
            let refused = try { await C.plan(start, reviewer, 2); false } catch e { true };
            fn project(brief) { reviewer(brief).result.intent }
            [refused, (await C.plan(start, project, 2)).intent]
        '''
        with Framework(':memory:', settings=Settings(':memory:')) as app:
            app.create_project('p', source=source, capabilities=[])
            result = app.start('p', 1, None, mode='source').result(10)
        self.assertEqual(result, [True, {'axis': 4}])

    def test_native_arbitration_only_sends_clamped_channels_to_simulated_robot(self):
        log = []
        with host(log) as app:
            result = run(app, CIRCUIT + '''
                async with await robot_open("rig") as rig {
                  let profile = robot_info(rig).actuators;
                  let desired = {pan:2, tilt:-2};
                  let delta = {pan:0.25, tilt:0};
                  let veto = C.decide(profile, desired, delta, {pan:null, tilt:[-2,2]});
                  let picked = circuit_decide(profile, desired, delta, {pan:[-0.5,0.5], tilt:[-2,2]});
                  let obs = await robot_observe(rig);
                  let cmd = robot_command(obs, picked.action, 1000);
                  let receipt = await rig(cmd);
                  let replay = try { await rig(cmd); null } catch e { e.code };
                  [veto.action, veto.blocked, picked.action, receipt.status,
                   receipt.targetVerified, replay]
                }
            ''')
        self.assertEqual(result, [None, ['pan'], {'pan': 0.5, 'tilt': -1},
                                  'sent', False, 'robot_command_used'])
        self.assertEqual([op for op, _ in log], ['open', 'observe', 'act', 'close'])
        self.assertEqual(log[2][1]['channels'], result[2])

    def test_transport_receipt_alone_cannot_commit_a_controller_checkpoint(self):
        # Even a successfully sent command supplies neither the next observation
        # nor a reward. Require reconciliation instead of replaying its effect.
        log = []
        initial = Framework.evaluate(CIRCUIT + '''
            let channel = {minimum:-1, maximum:1, unit:"normalized"};
            C.create("rig", {pan:channel, tilt:channel}, {pan:0.25, tilt:0}, [1], 0)
        ''')
        source = CIRCUIT + '''
            fn limit(view) { [-1, 1] }
            async fn send(cmd) {
              async with await robot_open("rig") as rig {
                let obs = await robot_observe(rig);
                robot_receipt_info(await rig(robot_command(obs, cmd.action, 1000)))
              }
            }
            let step = C.controller({pan:limit, tilt:limit}, fn(v){ {pan:0, tilt:0} },
                                    fn(cmd){ cmd.observation }, send, fn(ctx){ ctx.memory + 1 });
            export {step};
        '''
        with host(log) as app:
            app.create_project('p', source='throw "unexpected entry"',
                               files={'dot.chaos': source}, capabilities=['process.manage', 'robot.control'])
            app.create_process('p', 1, 'dot', definition(), state=initial)
            failed = wait_for(app, predicate=lambda p: p['status'] == 'needs_reconciliation', timeout=10)
            self.assertEqual((failed['turn'], failed['state']), (0, initial))
            self.assertIsNotNone(failed['pending'])
        self.assertEqual([op for op, _ in log], ['open', 'observe', 'act', 'close'])

    def test_decision_is_data_and_cannot_grant_robot_authority(self):
        log = []
        with host(log) as app:
            answer = run(app, CIRCUIT + START + '''
                let d = C.decide(profile, start.intent, {axis:0}, {axis:[-2,2]});
                [d.action, try { await robot_open("rig"); null } catch e { e.code }]
            ''', caps=[])
        self.assertEqual(answer, [{'axis': 2}, 'capability_error'])
        self.assertEqual(log, [])


if __name__ == '__main__':
    unittest.main()
