"""Bounds, counterexamples, and source/IDE/VM parity for local recovery."""
from pathlib import Path
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze, format_source


DEMO = (Path(__file__).resolve().parents[1] / 'examples/feedback/adapt.chaos').read_text()
IMPORT = 'import "std/dynamics" as D; import "std/world" as W;'
RECOVER = IMPORT + '''
let t = input.t;
let m = D.create(length(t.state),length(t.executed));
let p = W.plan([m],t,[[t.executed]],fn(c){0},maxError=0,maxSpread=0);
W.recover(p,input.target,noise=input.noise,margin=input.margin)
'''


def sample(positions, executed, observed, actions):
    return dict(id=['cell', 0, 1], state=positions, executed=executed, nextState=observed,
                nextActions=actions, reward=0, terminal=False)


def solve(t, target, noise, margin=0):
    return Evaluator().run(RECOVER, {'input': dict(t=t, target=target, noise=noise, margin=margin)})


class AdaptiveResponseTests(unittest.TestCase):
    def test_uncertain_direction_zero_excitation_and_negative_probe(self):
        t = sample([0, 1, 2, 1], [0, -2, 1, -1], [0, 0.5, 1, 1.125], [[1, 1, 1, 1]])
        result = solve(t, [2, 2, 2, 2], 0.125)
        bounds = result['recovery']['bounds']
        self.assertFalse(bounds['positive'])
        self.assertEqual(bounds['axes'], [
            dict(status='unobserved', lower=None, upper=None),
            dict(status='positive', lower=0.1875, upper=0.3125),
            dict(status='reversed', lower=-1.125, upper=-0.875),
            dict(status='ambiguous', lower=-0.25, upper=0)])
        self.assertEqual((result['status'], result['action'], result['trials']), ('blocked', None, []))

    def test_compare_each_gain_to_stopping_at_that_same_gain(self):
        # g in [1, 1.375]. Worst terminal error .75 looks better than
        # stopping's worst error 1, but at 1.375 stopping costs only .625.
        t = sample([0], [1], [1.1875], [[1], [0]])
        q = solve(t, [2], 0.1875)
        self.assertEqual([row['improvement'] for row in q['trials']], [-0.125, 0])
        self.assertEqual(q['status'], 'blocked')
        self.assertIsNone(q['index'])

    def test_interior_kink_matters_when_stop_can_hit_the_target(self):
        # g in [1, 3]. At the endpoints improvement is 1 and -1, but
        # at g=2 the probe is already on target and going back loses 2.
        t = sample([0], [1], [2], [[-1]])
        self.assertEqual(solve(t, [2], 1)['trials'][0]['improvement'], -2)

    def test_margin_ties_and_best_of_mask_l1_actions(self):
        t = sample([0, 0], [1, -1], [0.25, -0.25], [[0, 0], [0, -1], [1, 0], [1, -1]])
        choice = solve(t, [2, -2], 0.125)
        self.assertEqual((choice['action'], choice['index']), ([1, -1], 3))
        self.assertEqual(choice['trials'][3]['terms'], [0.125, 0.125])
        self.assertIsNone(solve(t, [2, -2], 0.125, margin=0.25)['action'])
        subset = dict(t, nextActions=t['nextActions'][:3])
        self.assertEqual(solve(subset, [2, -2], 0.125)['index'], 1)

    def test_invalid_bounds_masks_dimensions_and_targets_raise(self):
        t = sample([0], [1], [0.25], [[1]])
        for changes in [dict(noise=-1), dict(noise=True), dict(margin=-1), dict(margin=True),
                        dict(target=[False]), dict(target=[1, 2]), dict(target=[float('nan')]),
                        dict(t=dict(t, state=[0, 1], nextState=[0.25, 1])),
                        dict(t=dict(t, nextActions=[[True]]))]:
            with self.subTest(changes=changes), self.assertRaises(LanguageError):
                solve(**dict({'t': t, 'target': [2], 'noise': 0.125}, **changes))

    def test_cli_demo_closes_only_one_extra_turn_and_keeps_the_old_path(self):
        self.assertEqual(analyze(DEMO)['diagnostics'], [])
        for code in (DEMO, format_source(DEMO), load_executable(compile_executable(DEMO))):
            for gain, final, axis in [(None, 0.5, 'positive'), (-0.25, -0.25, 'reversed'),
                                      (0.0625, 0.0625, 'ambiguous'), (1, 2, None)]:
                with self.subTest(gain=gain):
                    ev = Evaluator()
                    row = ev.run(code, {'input': gain})
                    self.assertLess(ev.steps, 30000)
                    self.assertEqual(row['applied'], [1])
                    self.assertEqual(row['forecast'], 'drift' if axis else 'ready')
                    self.assertEqual(row['bounds'][0]['status'] if axis else row['bounds'], axis or [])
                    self.assertEqual(row['final'], [final])
                    self.assertEqual(row['action'], None if axis in ('reversed','ambiguous') else [1])


if __name__ == '__main__':
    unittest.main()
