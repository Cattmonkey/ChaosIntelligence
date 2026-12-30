"""Forecasts are not receipts. Compare paths, then adopt just one live intent."""
import json
from pathlib import Path
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze, format_source


SOURCE = (Path(__file__).resolve().parents[1] / 'examples/feedback/world.chaos').read_text()
BASE = '''
import "std/circuit" as C;
import "std/dynamics" as D;
import "std/neural" as N;
import "std/replay" as R;
import "std/world" as W;
fn gain(k) { D.create(1,1,models=[[N.dense([[0,k]],[0])]]) }
let m = gain(1);
let t = {id:["cart",0,1], state:[0], executed:[0], nextState:[0], terminal:false, reward:0};
fn goal(p) { abs(1 - p.states[length(p.states) - 1][0]) }
fn never(p) { throw "Unexpected scoring call" }
'''


def evaluate(script, data=None):
    return Evaluator().run(BASE + script, {'input': data})


class WorldTests(unittest.TestCase):
    def test_circuit_probe_and_drift_after_real_local_limiting(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        drift = dict(trainingSteps=2, requested=2, applied=1, costs=[1, 0, 2], firstAction=[1],
                     forecast=[1], observed=[0.25], error=0.75, status='drift', nextAction=None)
        ok = dict(drift, observed=[1], error=0, status='ready', nextAction=[1])
        for program in (SOURCE, format_source(SOURCE), load_executable(compile_executable(SOURCE))):
            for value, expected in ((None, drift), (1, ok)):
                ev = Evaluator()
                self.assertEqual(ev.run(program, {'input': value}), expected)
                self.assertLess(ev.steps, 30000)

    def test_drift_decision_is_independent_of_reaching_the_goal(self):
        result = Evaluator().run(SOURCE, {'input': 1.5})
        self.assertEqual((result['error'], result['status'], result['nextAction']), (0.5, 'ready', [1]))
        # At gain 2 an all-zero plan would reach the goal, but the error
        # is already outside the range the frozen model may be used in.
        result = Evaluator().run(SOURCE, {'input': 2})
        self.assertEqual((result['observed'], result['status'], result['nextAction']), ([2], 'drift', None))

    def test_models_roll_forward_independently_and_compare_worst_cost(self):
        plan = evaluate('''
          W.plan([m,gain(2)],t,[[[1],[1]],[[0],[0]],[[0.5],[0.25]]],goal,
                 maxError=0,maxSpread=2)
        ''')
        a, b, c = plan['trials']
        self.assertEqual(a['states'], [[[1], [2]], [[2], [4]]])
        self.assertEqual((a['spread'], a['score'], a['costs']), (2, 3, [1, 3]))
        self.assertEqual((b['score'], c['score']), (1, 0.5))
        self.assertEqual((plan['index'], plan['action'], plan['intent']), (2, [0.5], None))
        for call in ['R.transition(input,requireMask=false)', 'D.learn(m,input)', 'C.sample(input,["x"])']:
            with self.subTest(call=call), self.assertRaises(LanguageError):
                evaluate(call, c)

    def test_equal_scores_choose_first_and_one_veto_rejects_the_path(self):
        plan = evaluate('''
          fn constrained(p) {
            if p.states[0][0] > 1 { null } else { goal(p) }
          }
          W.plan([m,gain(2)],t,[[[1]],[[0.5]],[[0.5]]],constrained,maxError=0,maxSpread=1)
        ''')
        self.assertEqual((plan['index'], plan['action']), (1, [0.5]))
        self.assertEqual(plan['trials'][0]['status'], 'veto')
        self.assertEqual(plan['trials'][0]['costs'], [0, None])
        self.assertIsNone(plan['trials'][0]['score'])

    def test_mask_only_binds_first_step_and_late_divergence_skips_cost(self):
        plan = evaluate('''
          let source = set(t,"nextActions",[[1]]);
          W.plan([m,gain(2)],source,[[[0],[1]],[[1],[2]]],never,maxError=0,maxSpread=1)
        ''')
        self.assertEqual((plan['status'], plan['action']), ('blocked', None))
        self.assertEqual([row['status'] for row in plan['trials']], ['masked', 'uncertain'])
        self.assertEqual(plan['trials'][1]['spread'], 3)
        self.assertEqual(plan['trials'][0]['states'], [])
        accepted = evaluate('''
          W.plan([m],set(t,"nextActions",[[1]]),[[[1],[0]]],goal,maxError=0,maxSpread=0)
        ''')
        self.assertEqual(accepted['action'], [1])

    def test_shared_bias_or_terminal_blocks_before_rollouts(self):
        for done in (True, False):
            plan = evaluate('''
              let sample = merge(t,{terminal:input,executed:[1],nextState:[3]});
              W.plan([m,m],sample,[[[1]]],never,maxError=1,maxSpread=0)
            ''', done)
            self.assertEqual(plan['status'], 'terminal' if done else 'drift')
            self.assertEqual((plan['error'], plan['predictions']), (2, [[1], [1]]))
            self.assertEqual((plan['action'], plan['trials']), (None, []))
        self.assertEqual(evaluate('''
          W.plan([m],set(t,"nextState",[1]),[[[0]]],goal,maxError=1,maxSpread=0).status
        '''), 'ready')

    def test_no_immediate_in_sample_validation(self):
        with self.assertRaises(LanguageError) as caught:
            evaluate('''
              let sample = merge(t,{executed:[1],nextState:[10]});
              let trained = D.learn(D.create(1,1,rate=0.5),sample).model;
              W.plan([trained],sample,[[[1]]],goal,maxError=0,maxSpread=0)
            ''')
        self.assertIn('before training', caught.exception.value)

    def test_checkpoint_adoption_preserves_channel_order_and_expires(self):
        s, p = evaluate('''
          let profile = {x:{minimum:-2,maximum:2,unit:"grid"}, y:{minimum:-2,maximum:2,unit:"grid"}};
          let start = C.create("cart",profile,{x:0,y:0},[0],ttl=9);
          let pair = D.create(1,2,models=[[N.dense([[0,1,0]],[0])]]);
          let plan = W.plan([pair],set(t,"executed",[0,0]),[[[1,-1]],[[0,1]]],goal,
                            maxError=0,maxSpread=0,channels=["y","x"]);
          [set(start,"turn",1),plan]
        ''')
        def adopt(state, proposal):
            packed = json.loads(json.dumps([state, proposal]))
            return evaluate('W.adopt(input[0],input[1])', packed)
        after = adopt(s, p)
        self.assertEqual(after['intent'], dict(x=-1, y=1))
        self.assertEqual((after['turn'], after['revision'], after['expires']), (1, 1, 2))
        for state in (after, dict(s, key='other'), dict(s, turn=2), dict(s, observation=[1])):
            with self.subTest(state=state), self.assertRaises(LanguageError):
                adopt(state, p)
        for bad in (dict(p, channels=['x','y']), dict(p, channels=[]), dict(p, status='drift'),
                    dict(p, error=-1), dict(p, action=[1, 1]), dict(p, index=1, action=[0,1],
                    intent={'x':1, 'y':0}), dict(p, trials=[dict(p['trials'][0], score=-100)])):
            with self.subTest(bad=bad), self.assertRaises(LanguageError):
                adopt(s, bad)

    def test_invalid_plan_inputs_raise_instead_of_becoming_blocked(self):
        for args in (
            '[],t,[[[1]]],goal', '[m,m,m,m,m],t,[[[1]]],goal', '[m],t,[],goal',
            '[m],t,[[]],goal', '[m],t,[[[1]],[[1],[2]]],goal', '[m],t,[[[1,2]]],goal',
            '[m],t,[[[true]]],goal', '[m],t,[[[0],[0],[0],[0],[1]]],goal',
            '[m],t,[[[1]] for i in range(9)],goal', '[m],t,[[[1]]],fn(p){ false }',
            '[m],t,[[[1]]],goal,channels=[""]', '[m],t,[[[1]]],goal,channels=["a","b"]',
            '[m],set(t,"nextActions",[]),[[[1]]],goal', '[m],t,[[[1]]],goal,maxError=-1',
        ):
            with self.subTest(args=args), self.assertRaises(LanguageError):
                flags = ',maxSpread=0' if 'maxError=' in args else ',maxError=1,maxSpread=0'
                evaluate('W.plan(' + args + flags + ')')


if __name__ == '__main__':
    unittest.main()
