"""Closed, replayable residual models trained only on the applied action."""
import json
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze, format_source


IMPORT = 'import "std/dynamics" as D;'
PAIR = IMPORT + '''
let m = D.create(1,1,rate=0.5);
let a = {id:["left",0,1], state:[0], executed:[1], nextState:[2], reward:-9, terminal:true};
let b = {id:["right",0,1], state:[0], executed:[-1], nextState:[-2], reward:4, terminal:true};
let first = D.learn(m,a);
let second = D.learn(first.model,b);
[m,first,second,D.predict(second.model,[5],[0.5]),D.predict(m,[5],[0.5])]
'''


def evaluate(expr, **values):
    return Evaluator().run(IMPORT + expr, {'input': values})


class DynamicsTests(unittest.TestCase):
    def test_default_fit_reports_pre_update_residual_and_matches_executable(self):
        self.assertEqual(analyze(PAIR)['diagnostics'], [])
        ev = Evaluator()
        actual = ev.run(PAIR)
        self.assertLess(ev.steps, 30000)
        original, first, second, probe, identity = actual
        self.assertEqual(original['steps'], 0)
        self.assertEqual(first['prediction'], [0])
        self.assertEqual(first['residual'], [2])
        self.assertEqual(first['model']['models'][0][0]['weights'], [[0, 1]])
        self.assertEqual(first['model']['models'][0][0]['bias'], [1])
        self.assertEqual(second['prediction'], [0])
        self.assertEqual(second['residual'], [-2])
        self.assertEqual(second['model']['steps'], 2)
        self.assertEqual(second['model']['models'][0][0]['weights'], [[0, 2]])
        self.assertEqual(probe, [6])
        self.assertEqual(identity, [5])
        for src in (format_source(PAIR), load_executable(compile_executable(PAIR))):
            self.assertEqual(Evaluator().run(src), actual)

    def test_coupled_heads_train_from_same_multi_axis_snapshot(self):
        # x=[1,2,3,-1], target delta=[2,-1]. At zero weights each row's
        # first update is rate * delta[i] * x, with bias rate * delta[i].
        t = dict(id=['cart', 2, 7], state=[1,2], executed=[3,-1], reward=4,
                 nextState=[3,1], terminal=False, nextActions=[[0,0]])
        update = evaluate('D.learn(D.create(2,2,rate=0.25),input.t)', t=t)
        m = update['model']
        self.assertEqual(m['steps'], 1)
        self.assertEqual(update['prediction'], [1,2])
        self.assertEqual(update['residual'], [2,-1])
        self.assertEqual(m['models'][0][0]['weights'], [[0.5,1,1.5,-0.5]])
        self.assertEqual(m['models'][1][0]['weights'], [[-0.25,-0.5,-0.75,0.25]])
        restored = json.loads(json.dumps(m))
        # For x'=[-1,2,-1,0], x . x' = 0, leaving just the bias.
        self.assertEqual(evaluate('D.predict(input.m,[-1,2],[-1,0])', m=restored), [-0.5,1.75])
        alt = dict(t, reward=-100, nextActions=[[-3,4]])
        self.assertEqual(evaluate('D.learn(D.create(2,2,rate=0.25),input.t)', t=alt), update)

    def test_deep_model_uses_network_outputs_as_displacement_not_absolute_state(self):
        initial, result = evaluate('''
          import "std/neural" as N;
          let h = N.dense([[1,2]],[-1],"relu");
          let y = N.dense([[0.5]],[1]);
          let m = D.create(1,1,rate=0.25,models=[[h,y]]);
          let t = {id:["x",0,1], state:[1], executed:[2], nextState:[6], reward:0, terminal:true};
          [m,D.learn(m,t)]
        ''')
        self.assertEqual(initial['models'][0][0]['weights'], [[1,2]])
        self.assertEqual(result['prediction'], [4])
        self.assertEqual(result['residual'], [2])
        hidden, readout = result['model']['models'][0]
        self.assertEqual((hidden['weights'], hidden['bias']), ([[1.25,2.5]],[-0.75]))
        self.assertEqual((readout['weights'], readout['bias']), ([[2.5]],[1.5]))

    def test_circuit_and_replay_agree_without_resending_or_training_on_proposal(self):
        sample, row, a, b = evaluate('''
          import "std/circuit" as C;
          import "std/replay" as R;
          let key = ["run",0,1];
          let e = {id:key,status:"observed",before:[0],
                   decision:{proposal:{x:4},action:{x:1},blocked:[]},
                   receipt:{id:key,executed:{x:1},observation:[2],reward:9,done:false}};
          let t = C.sample(e,["x"]);
          let memory = R.record(R.create(["run"],["x"]), e, [[1],[-1]]);
          let saved = R.draw(memory,1).samples[0];
          let m = D.create(1,1,rate=0.5);
          [t, saved, D.learn(m,t), D.learn(m,saved)]
        ''')
        self.assertNotIn('nextActions', sample)
        self.assertEqual(row['nextActions'], [[1],[-1]])
        self.assertEqual(a, b)
        self.assertEqual(a['model']['models'][0][0]['weights'], [[0,1]])

    def test_all_supplied_masks_and_transition_fields_are_checked(self):
        t = dict(id=['arm',0,1], state=[1], executed=[2], nextState=[2], reward=0, terminal=False)
        for bad in [dict(t, nextActions=[]), dict(t, terminal=True, nextActions=[[1]]),
                    dict(t, nextActions=[[True]]), dict(t, state=[1,2], nextState=[2,4]),
                    dict(t, executed=[1,2]), dict(t, executed=[True]), dict(t, extra='tag'),
                    dict(t, id=['arm',True,1]), dict(t, nextState=[float('nan')])]:
            with self.subTest(t=bad), self.assertRaises(LanguageError):
                evaluate('D.learn(D.create(1,1),input.t)', t=bad)

    def test_bad_widths_models_and_restored_parameters_fail(self):
        for expression in ('D.create(0,1)', 'D.create(65,1)', 'D.create(1,0)', 'D.create(1,17)',
                           'D.create(1,1,rate=true)', 'D.create(1,1,rate=0)',
                           'D.create(1,1,models=[[]])', 'D.create(1,1,models=[N.dense([[1,2]],[0])])',
                           'D.create(2,1,models=[[N.dense([[1,2,3]],[0])]])',
                           'D.create(1,1,models=[[N.dense([[1]],[0])]])',
                           'D.create(1,1,models=[[N.dense([[1,2],[2,3]],[0,0])]])',
                           'D.predict(m,[0,1],[])', 'D.predict(m,[1],[true])',
                           'D.predict(set(m,"rate",-1),[1],[1])', 'D.predict(set(m,"steps",true),[1],[1])',
                           'D.predict(set(m,"extra",1),[1],[1])', 'D.predict(set(m,"models",[[]]),[1],[1])'):
            with self.subTest(expression=expression), self.assertRaises(LanguageError):
                evaluate('import "std/neural" as N; let m=D.create(1,1);' + expression)


if __name__ == '__main__':
    unittest.main()
