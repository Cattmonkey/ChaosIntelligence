"""Value learning is an ordinary pure Chaos transition over serializable data."""
import json
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze


IMPORTS = 'import "std/neural" as N; import "std/reinforce" as R;'
LINEAR = 'let q = R.create([N.dense([[2, -1]], [0.25])], rate=0.1, gamma=0.5, sync=2);'
HIDDEN = '''
let net = [N.dense([[0, 1]], [0], "softsign"), N.dense([[0.1]], [0])];
let q = R.create(net, rate=0.5, sync=2);
'''


def evaluate(source, **values):
    return Evaluator().run(IMPORTS + source, {'input': values})


class Reinforce(unittest.TestCase):
    def test_masked_td_target_and_executed_action_credit(self):
        result = evaluate(LINEAR + '''
            let proposed = R.choose(q, [1], [[-1], [1]]);
            let actual = [1];
            let step = R.learn(q, [1], actual, -2, [2], [[0], [3]], false);
            {original:q, proposed:proposed, step:step}
        ''')
        self.assertEqual(result['proposed'], dict(action=[-1], index=0, values=[3.25, 1.25]))
        step = result['step']
        self.assertAlmostEqual(step['prediction'], 1.25)
        # -1 is not an available next action. The maximum of 4.25 and 1.25 is 4.25.
        target = -2 + 0.5 * 4.25
        td = target - 1.25
        self.assertAlmostEqual(step['target'], target)
        self.assertAlmostEqual(step['error'], td)
        self.assertAlmostEqual(step['loss'], 0.5 * td * td)
        online = step['learner']['online'][0]
        self.assertEqual(online['weights'], [[2 + 0.1 * td, -1 + 0.1 * td]])
        self.assertEqual(online['bias'], [0.25 + 0.1 * td])
        self.assertEqual(step['learner']['target'], result['original']['online'])
        self.assertEqual(result['original']['steps'], 0)
        self.assertFalse(step['synced'])

    def test_frozen_target_is_used_before_periodic_copy_and_after_resume(self):
        advance = 'R.learn(input.q, [1], [0], 0, [1], [[0]], false)'
        initial = evaluate(LINEAR + 'q')
        first = evaluate(advance, q=initial)
        second = evaluate(advance, q=json.loads(json.dumps(first['learner'])))
        self.assertNotEqual(second['prediction'], first['prediction'])
        self.assertEqual(second['target'], first['target'])
        self.assertTrue(second['synced'])
        self.assertEqual(second['learner']['steps'], 2)
        self.assertEqual(second['learner']['online'], second['learner']['target'])
        third = evaluate(advance, q=second['learner'])
        self.assertFalse(third['synced'])
        self.assertAlmostEqual(third['target'], 0.5 * third['prediction'])
        self.assertNotEqual(third['target'], second['target'])
        uninterrupted = evaluate('''
            import "std/feedback" as F;
        ''' + LINEAR + '''
            fn step(ctx) {
              let update = R.learn(ctx.state, [1], [0], 0, [1], [[0]], false);
              process_step(update.learner, update.target)
            }
            await F.run(step, q, 3)
        ''')
        self.assertEqual(uninterrupted['state'], third['learner'])
        self.assertEqual(uninterrupted['output'], third['target'])

    def test_delayed_reward_reaches_predecessor_with_zero_immediate_reward(self):
        # Two states, one delayed reward. Only the second transition reaches
        # a terminal. Replay the first transition after learning the second.
        result = evaluate('''
            let q = R.create([
              N.dense([[1, 0], [0, 1]], [0, 0], "relu"),
              N.dense([[0, 0]], [0])
            ], rate=0.25, gamma=0.9, sync=1, stateWidth=1);
            let end = R.learn(q, [1], [0], 2, [], [], true);
            let before = R.choose(end.learner, [0], [[-1], [1]]);
            let start = R.learn(end.learner, [0], [1], 0, [1], [[0]], false);
            let after = R.choose(start.learner, [0], [[-1], [1]]);
            {before:before, after:after, target:start.target, error:start.error}
        ''')
        self.assertEqual(result['before']['values'], [0.5, 0.5])
        self.assertEqual(result['before']['action'], [-1])
        self.assertAlmostEqual(result['target'], 0.9)
        self.assertAlmostEqual(result['error'], 0.4)
        self.assertEqual(result['after']['action'], [1])
        for actual, expected in zip(result['after']['values'], [0.6, 0.7]):
            self.assertAlmostEqual(actual, expected)

    def test_terminal_target_is_reward_with_no_successor(self):
        result = evaluate(LINEAR + '''
            [R.learn(q, [1], [1], -2, [], [], true),
             R.learn(q, [1], [1], -2, [100], [[1]], true)]
        ''')
        self.assertEqual(result[0], result[1])
        self.assertEqual(result[0]['target'], -2)

    def test_feature_partition_is_explicit_or_bound_by_first_learning_step(self):
        model = 'let net = [N.dense([[1, 2, 3]], [0])];'
        make = 'R.learn(R.create(net), [1], [2, 3], 0, [], [], true).learner'
        learned = evaluate(model + make)
        self.assertEqual(learned['stateWidth'], 1)
        explicit = evaluate(model + 'R.create(net, stateWidth=1)')
        for q in [learned, explicit]:
            for wrong in ['R.choose(input.q, [1, 2], [[3]])', 'R.value(input.q, [1, 2], [3])',
                          'R.learn(input.q, [1, 2], [3], 0, [], [], true)']:
                with self.subTest(expr=wrong, steps=q['steps']), self.assertRaises(LanguageError):
                    evaluate(wrong, q=q)
        with self.assertRaises(LanguageError):
            evaluate('R.value(merge(input.q, {stateWidth:null}), [1], [2, 3])', q=learned)

    def test_corrupt_frozen_layers_cannot_escape_even_in_a_terminal_update(self):
        for layer in ['{weights:[[1, true]], bias:[0], activation:"linear"}',
                      '{weights:[[1, 2]], bias:[0], activation:"relu"}',
                      '{weights:[[1, 2]], bias:[0], activation:"linear", extra:0}',
                      '{weights:[[1, 2]], bias:[fn(x) { x }], activation:"linear"}',
                      '{weights:[[1, 2, 3]], bias:[0], activation:"linear"}']:
            expr = ('let bad = merge(q, {target:[' + layer + ']});'
                    'R.learn(bad, [1], [1], 0, [], [], true)')
            with self.subTest(layer=layer), self.assertRaises(LanguageError):
                evaluate(LINEAR + expr)

    def test_stable_tie_explicit_exploration_and_mask(self):
        result = evaluate('''
            let q = R.create([N.dense([[1, 0]], [-2])]);
            let actions = [[3], [1], [-2]];
            [R.choose(q, [0], actions), R.choose(q, [0], actions, explore=2),
             R.choose(q, [0], [[1]]), R.value(q, [0], [3])]
        ''')
        self.assertEqual(result[0], dict(index=0, action=[3], values=[-2]*3))
        self.assertEqual(result[1], dict(index=2, action=[-2], values=[-2]*3))
        self.assertEqual(result[2], dict(index=0, action=[1], values=[-2]))
        self.assertEqual(result[3], -2)

    def test_hidden_layer_updates_change_greedy_return_in_source_and_image(self):
        # Deterministic one-step environment: moving left pays +1, moving right -1.
        source = IMPORTS + HIDDEN + '''
            let actions = [[-1], [1]];
            fn play(agentState, i) {
              let pick = R.choose(agentState, [0], actions, explore=i);
              let reward = -pick.action[0];
              R.learn(agentState, [0], pick.action, reward, [], [], true).learner
            }
            let fitted = play(play(q, 0), 1);
            fn test(l) { -R.choose(l, [0], actions).action[0] }
            {before:test(q), after:test(fitted), original:q.online, trained:fitted.online}
        '''
        self.assertEqual(analyze(source)['diagnostics'], [])
        ev = Evaluator()
        result = ev.run(source)
        self.assertLess(ev.steps, 30000)
        self.assertEqual(result['before'], -1)
        self.assertEqual(result['after'], 1)
        for old, new in zip(result['original'], result['trained']):
            self.assertNotEqual(old['weights'], new['weights'])
        self.assertEqual(Evaluator().run(load_executable(compile_executable(source))), result)

    def test_reject_invalid_parameters_vectors_and_checkpoints(self):
        bad = (
            'R.create([])', 'R.create([N.dense([[1]], [0])])',
            'R.create(q.online, rate=0)', 'R.create(q.online, gamma=-0.1)',
            'R.create(q.online, gamma=1.1)', 'R.create(q.online, sync=0)',
            'R.create(q.online, stateWidth=0)', 'R.create(q.online, stateWidth=2)',
            'R.create(q.online, stateWidth=true)', 'R.create(q.online, sync=true)', 'R.choose(q, [1], [])',
            'R.choose(q, [1], [[1]], explore=true)', 'R.choose(q, [1], [[1]], explore=1)',
            'R.choose(q, [1], [[1]], explore=-1)', 'R.value(q, [], [0, 1])',
            'R.value(q, [1], [true])', 'R.value(q, [1, 2], [])',
            'R.learn(q, [0], [1], 1, [1], [], false)',
            'R.learn(q, [0], [1], 1, [1, 2], [[1]], false)',
            'R.learn(q, [0], [1], true, [], [], true)',
            'R.learn(q, [0], [1], 0, [false], [], true)',
            'R.learn(q, [0], [1], 0, [1], [[0, 1]], true)',
            'R.learn(q, [0], [1], 1, [], [], 1)',
            'R.learn(merge(q, {steps:-1}), [0], [1], 1, [], [], true)',
            'R.value(merge(q, {target:[]}), [0], [1])',
            'R.choose(merge(q, {gamma:10}), [0], [[0]])',
        )
        for expr in bad:
            with self.subTest(expr=expr), self.assertRaises(LanguageError):
                evaluate(LINEAR + expr)


if __name__ == '__main__':
    unittest.main()
