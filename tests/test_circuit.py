"""End-to-end checks of arbitration, delayed plans and observed transitions."""
import unittest
from pathlib import Path

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.circuit import circuit_decide
from chaos.ide_language import analyze, format_source

ROOT = Path(__file__).resolve().parents[1]
AXIS = dict(minimum=-2, maximum=4, unit='grid')
IMPORTS = 'import "std/circuit" as C; import "std/feedback" as F;'
START = IMPORTS + '''
let profile = {x:{minimum:-2, maximum:4, unit:"grid"}, y:{minimum:-1, maximum:1, unit:"grid"}};
let s = C.create("motion", profile, {x:4,y:1}, [0], 0, ttl=1);
fn limit(c) { [-2,2] }
fn correct(c) { {x:c.memory,y:0} }
fn predict(c) { [c.observation[0] + c.action.x] }
fn simulate(c) {
  {id:c.id, executed:c.action, done:false, observation:[c.observation[0]+c.action.x/2], reward:1}
}
fn adapt(c) { c.memory + c.evidence.residual[0] }
fn never(c) { throw "forbidden callback" }
let step = C.controller({x:limit,y:limit}, correct, predict, simulate, adapt);
'''


class CircuitTests(unittest.TestCase):
    def test_intersect_after_correction_and_block_entire_vector(self):
        p = dict(a=AXIS, b=AXIS)
        intent, correction = dict(a=-2, b=1), dict(a=-1, b=4)
        result = circuit_decide(p, intent, correction, dict(a=[-8, 0], b=[1, 2]))
        self.assertEqual(result['action'], dict(a=-2, b=2))
        self.assertEqual(result['limited'], ['a', 'b'])
        self.assertEqual(result['blocked'], [])
        for limit in (None, [5, 8]):
            result = circuit_decide(p, intent, correction, dict(a=limit, b=[2, 2]))
            self.assertIsNone(result['action'])
            self.assertEqual(result['blocked'], ['a'])
        result['proposal']['a'] = 1
        self.assertEqual(intent['a'], -2)

    def test_invalid_data_is_never_a_silent_veto(self):
        for x, d, pair in ((1, True, None), (0, 1, [2, 1]), (True, 0, [1, 1]),
                           (0, 0, [0, float('inf')]), (0, 0, 'stop'), (1e308, 1e308, None)):
            with self.subTest(x=x, d=d, pair=pair), self.assertRaises(LanguageError):
                circuit_decide(dict(a=AXIS), dict(a=x), dict(a=d), dict(a=pair))
        with self.assertRaises(LanguageError):
            circuit_decide(dict(a=AXIS), dict(a=1), dict(a=0), dict(b=None))

    def test_pending_plan_does_not_stall_turn_and_next_turn_uses_residual(self):
        result = Evaluator().run(START + '''
          let opened = channel();
          let release = channel();
          async fn slow(brief) {
            await channel_send(opened, brief.turn);
            let delta = (await channel_receive(release)).value;
            {x:delta, y:0}
          }
          async with task_group() as group {
            let future = group.spawn(C.plan(s, slow, 2));
            let began = (await channel_receive(opened)).value;
            let first = await F.run(step, s, 1);
            await channel_send(release, 2);
            let updated = C.adopt(first.state, await future);
            let second = await F.run(step, updated, 1, offset=updated.turn);
            [began, first.state, updated, second]
          }
        ''')
        began, first, updated, last = result
        self.assertEqual((began, first['turn'], first['memory']), (0, 1, -1))
        self.assertEqual((updated['revision'], updated['expires']), (1, 2))
        self.assertEqual(last['output']['id'], ['motion', 1, 2])
        self.assertEqual(last['output']['decision']['action']['x'], 1)
        self.assertEqual(last['state']['observation'], [1.5])

    def test_limb_and_correction_jobs_start_before_any_ordered_join(self):
        output = Evaluator().run(START + '''
          let gate = channel();
          async fn first(c) { await channel_receive(gate); await channel_receive(gate); [0,1] }
          async fn second(c) { await channel_send(gate,0); [-1,1] }
          async fn delta(c) { await channel_send(gate,1); correct(c) }
          let run = C.controller({x:first, y:second}, delta, predict, simulate, adapt);
          (await run({state:s,turn:1})).output
        ''')
        self.assertEqual(output['decision']['action'], dict(x=1, y=1))

    def test_bad_peer_interrupts_blocked_sibling(self):
        for other, delta in (('fn(c) { [1,0] }', 'correct'), ('limit', 'fn(c) { {x:1} }')):
            ev = Evaluator()
            with self.assertRaises(LanguageError) as caught:
                ev.run(START + '''
                  let gate = channel();
                  async fn wait(c) { await channel_receive(gate) }
                  let run = C.controller({x:wait,y:''' + other + '},' + delta + ''',never,never,never);
                  await run({state:s,turn:1})
                ''')
            self.assertRegex(str(caught.exception.value or caught.exception), 'local interval|channels must exactly')
            self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_veto_and_expiration_consume_no_transition(self):
        blocked, expired = Evaluator().run(START + '''
          let veto = C.controller({x:fn(c){null}, y:limit}, correct, never, never, never);
          let off = C.controller({x:never,y:never}, never, never, never, never);
          let first = await F.run(step,s,1);
          [await F.run(veto,s,1), await F.run(off,first.state,1,offset=1)]
        ''')
        for frame, status, turn in ((blocked, 'blocked', 0), (expired, 'expired', 1)):
            self.assertTrue(frame['done'])
            self.assertEqual(frame['output']['status'], status)
            self.assertEqual(frame['state']['turn'], turn)

    def test_wrong_turn_and_expired_foreign_or_superseded_plans_fail(self):
        for attempt in ('C.adopt(first.state,d)', 'C.adopt(C.adopt(s,d),d)',
                        'C.adopt(s,set(d,"key","other"))', 'C.adopt(s,set(d,"issued",1))',
                        'C.adopt(s,set(d,"expires",1000001))',
                        'await F.run(step,first.state,1)', 'await step({state:s,turn:2})'):
            with self.subTest(attempt=attempt), self.assertRaises(LanguageError) as caught:
                Evaluator().run(START + '''
                  let first = await F.run(step,s,1);
                  let d = await C.plan(s,fn(c){ c.intent },1);
                ''' + attempt)
            self.assertRegex(caught.exception.value, 'intent|lifetime|order')

    def test_receipt_must_match_before_any_learning(self):
        for change in ('id:["motion",0,0]', 'executed:c.action.x', 'executed:{x:4,y:1}',
                       'observation:[1,2]', 'reward:true', 'done:1', 'sent:true'):
            with self.subTest(change=change), self.assertRaises(LanguageError) as caught:
                Evaluator().run(START + '''
                  fn mismatch(c) { merge(simulate(c), {''' + change + '''}) }
                  let run = C.controller({x:limit,y:limit},correct,predict,mismatch,never);
                  await run({state:s,turn:1})
                ''')
            self.assertIn('mismatched', caught.exception.value)

    def test_project_applied_channels_from_a_restored_frame(self):
        e = Evaluator().run(START + '(await F.run(step,s,1)).output')
        source = IMPORTS + 'C.sample(input.e, input.names)'
        sample = Evaluator().run(source, {'input': dict(e=e, names=['y', 'x'])})
        self.assertEqual(sample, dict(id=['motion', 0, 1], state=[0], executed=[1, 2],
                                      reward=1, nextState=[1], terminal=False))
        for names, record in (([], e), (['x', 'x'], e), (['unknown'], e),
                              (['x'], dict(e, status='blocked')), (['x'], dict(e, id=['motion', 0, 2])),
                              (['x'], dict(e, receipt=dict(e['receipt'], executed=dict(x=2, y=0))))):
            with self.subTest(names=names, status=record['status']), self.assertRaises(LanguageError):
                Evaluator().run(source, {'input': dict(e=record, names=names)})

    def test_shapes_signatures_and_examples_survive_real_compilation(self):
        fields = analyze('let d=circuit_decide({}, {}, {}, {}); d.')['completions']
        self.assertTrue({'limited', 'action', 'proposal', 'correction', 'limits', 'blocked'}
                        <= {field['label'] for field in fields})
        signature = analyze(IMPORTS + 'C.controller(')['signatureHelp']
        self.assertEqual([p['name'] for p in signature['parameters']],
                         ['limbs', 'correct', 'predict', 'advance', 'adapt'])
        source = (ROOT / 'examples/circuit.chaos').read_text()
        self.assertEqual(analyze(source)['diagnostics'], [])
        expected = dict(requested=4, executed=2, predicted=6, observed=5, goalGap=5,
                        residual=-1, td=2, inheritedGain=0.5, winner='child', updates=2,
                        probe=dict(correction=0.5, executed=1, observed=5.5, residual=0))
        for program in (source, format_source(source), load_executable(compile_executable(source))):
            self.assertEqual(Evaluator().run(program), expected)

    def test_paired_negative_control_and_holdout(self):
        source = (ROOT / 'examples/feedback/credit.chaos').read_text()
        out = Evaluator().run(source)
        correct = dict(gain=0.53125, mae=0.03125, reward=0, violations=0)
        self.assertEqual(out['control'], dict(executed=correct, proposal=correct))
        self.assertEqual(out['clipped']['executed'], correct)
        self.assertEqual(out['clipped']['proposal'], dict(gain=0.296875, mae=0.203125, reward=-1, violations=0))


if __name__ == '__main__':
    unittest.main()
