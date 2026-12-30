"""Recovery consumes a drift decision. Only the controller can produce the next receipt."""
import json
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze, format_source


IMPORTS = '''
import "std/circuit" as C;
import "std/dynamics" as D;
import "std/neural" as N;
import "std/replay" as R;
import "std/world" as W;
'''
CONTROLLER = IMPORTS + '''
let m = D.create(1,1,models=[[N.dense([[0,1]],[0])]]);
let channels = ["drive"];
let moves = [[1],[0],[-1]];
let profile = {drive:{minimum:-2,maximum:2,unit:"grid"}};
fn limit(v) { if v.turn == 1 { [-1,1] } else { [-0.5,0.5] } }
fn simulate(c) {
  {id:c.id,executed:c.action,observation:[c.observation[0]+0.25*c.action.drive],
   reward:0,done:false}
}
let step = C.controller({drive:limit},fn(v) { {drive:0} },
  fn(c) { D.predict(m,c.observation,[c.action.drive]) },simulate,fn(c) { c.memory });
'''
SOURCE = CONTROLLER + '''
let start = C.create("cart",profile,{drive:2},[0],ttl=9);
let frame = await step({state:start,turn:1});
let t = set(C.sample(frame.output,channels),"nextActions",moves);
fn worker(brief) { throw "Worker called during drift" }
fn cost(path) { throw "Cost called during drift" }
let p = await W.propose([m],t,[worker],1,cost,maxError=0.5,maxSpread=0,channels=channels);
let reference = W.plan([m],t,[[[1]]],cost,maxError=0.5,maxSpread=0,channels=channels);
let q = W.recover(p,[2],noise=0.125,margin=0);
{frame:frame,sample:t,drift:p,same:p == reference,recovered:q}
'''


def restored(program, data):
    return Evaluator().run(program, {'input': json.loads(json.dumps(data, allow_nan=False))})


def adopt(state, decision):
    return restored(IMPORTS + 'W.adopt(input[0],input[1])', [state, decision])


class WorldRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = Evaluator().run(SOURCE)
        cls.frame = cls.result['frame']
        cls.drift = cls.result['drift']
        cls.recovered = cls.result['recovered']

    def test_drift_preserves_evidence_and_skips_proposals_and_scoring(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        help_ = analyze('import "std/world" as W; W.recover(')['signatureHelp']
        self.assertEqual([p['name'] for p in help_['parameters']], ['plan', 'target', 'noise', 'margin'])
        for program in (format_source(SOURCE), load_executable(compile_executable(SOURCE))):
            ev = Evaluator()
            self.assertEqual(ev.run(program), self.result)
            self.assertLess(ev.steps, 30000)
        p, q = self.drift, self.recovered
        self.assertTrue(self.result['same'])
        self.assertEqual((p['status'], p['action'], p['trials']), ('drift', None, []))
        self.assertEqual((p['predictions'], p['error']), ([[1]], 0.75))
        self.assertEqual(p['evidence'], self.result['sample'])
        self.assertEqual(q['recovery']['drift'], p)
        self.assertEqual((q['basis'], q['observation'], q['channels']), (['cart', 0, 1], [0.25], ['drive']))
        self.assertEqual((q['status'], q['index'], q['action'], q['intent']), ('ready', 0, [1], {'drive': 1}))

    def test_restored_intent_expires_after_one_turn_and_replay_uses_both_limited_actions(self):
        state = self.frame['state']
        current = adopt(state, self.recovered)
        self.assertEqual(current, dict(state, revision=1, expires=2, intent={'drive': 1}))
        next_frame, expired, rows = restored(CONTROLLER + '''
          let second = await step({state:input.current,turn:2});
          let third = await step({state:second.state,turn:3});
          let first = R.record(R.create(["cart"],channels,capacity=2),input.first,moves);
          let memory = R.record(first,second.output,moves);
          [second,third,R.draw(memory,2).samples]
        ''', dict(current=current, first=self.frame['output']))
        for frame, requested, applied in ((self.frame, 2, 1), (next_frame, 1, 0.5)):
            output = frame['output']
            self.assertEqual(output['decision']['proposal'], dict(drive=requested))
            self.assertEqual(output['receipt']['executed'], dict(drive=applied))
        self.assertEqual(rows[1], self.drift['evidence'])
        self.assertEqual(rows[1]['executed'], [1])
        self.assertEqual(rows[0], dict(rows[1], id=['cart', 1, 2], state=[0.25],
                                       executed=[0.5], nextState=[0.375]))
        self.assertTrue(expired['done'])
        self.assertEqual(expired['output']['status'], 'expired')
        self.assertEqual(expired['state'], next_frame['state'])

    def test_recovery_requires_live_drift_with_a_successor_mask(self):
        t = self.result['sample']
        bare = restored(IMPORTS + 'C.sample(input,["drive"])', self.frame['output'])
        for sample, tolerance, status in ((t, 1, 'ready'), (dict(t, nextActions=[[0]]), 1, 'blocked'),
                                          (dict(t, terminal=True, nextActions=[]), 1, 'terminal'),
                                          (bare, 0.5, 'drift')):
            with self.subTest(status=status):
                p = restored(CONTROLLER + '''
                  W.plan([m],input.sample,[[[1]]],fn(path){0},
                         maxError=input.tolerance,maxSpread=0,channels=channels)
                ''', dict(sample=sample, tolerance=tolerance))
                self.assertEqual(p['status'], status)
                with self.assertRaises(LanguageError):
                    restored(IMPORTS + 'W.recover(input,[2],noise=0)', p)

    def test_adoption_rejects_reuse_different_checkpoint_and_missing_channel_binding(self):
        state, q = self.frame['state'], self.recovered
        for other in (adopt(state, q), dict(state, key='other'), dict(state, turn=2),
                      dict(state, observation=[0.5])):
            with self.subTest(state=other), self.assertRaises(LanguageError):
                adopt(other, q)
        for channels in ([], ['other']):
            unbound = restored(CONTROLLER + '''
              let p = W.plan([m],input.sample,[[[1]]],fn(path){0},
                             maxError=0.5,maxSpread=0,channels=input.channels);
              W.recover(p,[2],noise=0.125)
            ''', dict(sample=self.result['sample'], channels=channels))
            self.assertEqual(unbound['status'], 'ready')
            with self.subTest(channels=channels), self.assertRaises(LanguageError):
                adopt(state, unbound)

    def test_recovery_binds_channel_order_before_adoption(self):
        state, q = Evaluator().run(IMPORTS + '''
          let axis = {minimum:-2,maximum:2,unit:"grid"};
          let s = C.create("pair",{x:axis,y:axis},{x:0,y:0},[0.25,-0.25]);
          let t = {id:["pair",0,1],state:[0,0],executed:[1,-1],nextState:s.observation,
                   terminal:false,reward:0,nextActions:[[1,-1]]};
          let p = W.plan([D.create(2,2)],t,[[[1,-1]]],fn(path){0},
                         maxError=0,maxSpread=0,channels=["y","x"]);
          [set(s,"turn",1),W.recover(p,[2,-2],noise=0)]
        ''')
        self.assertEqual(adopt(state, q)['intent'], dict(x=-1, y=1))
        with self.assertRaises(LanguageError):
            adopt(state, dict(q, channels=['x', 'y'], intent=dict(x=1, y=-1)))

    def test_adoption_recomputes_bounds_trials_and_choice_after_transport(self):
        q, p = self.recovered, self.drift
        r = q['recovery']
        bounds = r['bounds']
        changed = dict(bounds, axes=[dict(bounds['axes'][0], lower=0.25)])
        evidence = p['evidence']

        def with_drift(**changes):
            return dict(q, recovery=dict(r, drift=dict(p, **changes)))

        cases = {
            'original drift': p,
            'blocked': dict(q, status='blocked'),
            'choice': dict(q, index=1, action=[0], intent={'drive': 0}),
            'unchosen trial': dict(q, trials=q['trials'][:-1] + [dict(q['trials'][-1], improvement=5)]),
            'bounds': dict(q, recovery=dict(r, bounds=changed)),
            'margin': dict(q, recovery=dict(r, margin=1)),
            'target': dict(q, recovery=dict(r, target=[-2])),
            'error': with_drift(error=1),
            'executed': with_drift(evidence=dict(evidence, executed=[2])),
            'mask': with_drift(evidence=dict(evidence, nextActions=[[0]])),
        }
        for case, bad in cases.items():
            with self.subTest(case=case), self.assertRaises(LanguageError):
                adopt(self.frame['state'], bad)


if __name__ == '__main__':
    unittest.main()
