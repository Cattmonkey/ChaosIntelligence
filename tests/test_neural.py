"""Numerical and integration checks for pure Chaos dense networks."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chaos import (Evaluator, Framework, LanguageError, Registry, Settings,
                   compile_executable, load_executable)
from chaos.compute_backends import signal_tool
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'examples' / 'learning-neural.chaos'
IMPORT = 'import "std/neural" as N;'
MODEL = [
    {'weights': [[0.5, -0.3], [0.15, 0.4], [-0.3, 0.7]],
     'bias': [0.1, -0.1, 0.3], 'activation': 'softsign'},
    {'weights': [[0.7, -0.1, -0.6], [-0.2, 0.3, 0.5]],
     'bias': [0.4, 0.3], 'activation': 'relu'},
    {'weights': [[0.5, -0.7]], 'bias': [-0.13], 'activation': 'linear'},
]


def evaluate(expression, **values):
    return Evaluator().run(IMPORT + expression, {'input': values})


def reference(model, x):
    functions = {'softsign': lambda z: z / (1 + abs(z)),
                 'relu': lambda z: max(0, z), 'linear': lambda z: z}
    for layer in model:
        activate = functions[layer['activation']]
        x = [activate(sum(w * a for w, a in zip(row, x)) + b)
             for row, b in zip(layer['weights'], layer['bias'])]
    return x[0]


def coordinates(layer):
    yield layer['bias']
    yield from layer['weights']


class Neural(unittest.TestCase):
    def test_central_differences_for_every_parameter_and_input(self):
        model = deepcopy(MODEL)
        x, target = [0.75, -0.4], 0.9
        result = evaluate('N.gradients(input.model, input.x, input.y)', model=model, x=x, y=target)

        def loss():
            return (reference(model, x) - target) ** 2 / 2

        self.assertAlmostEqual(result['prediction'], reference(model, x))
        self.assertAlmostEqual(result['loss'], loss())
        self.assertEqual(len(result['layers']), len(model))

        def check(values, gradient):
            self.assertEqual(len(values), len(gradient))
            epsilon = 1e-6
            for i, value in enumerate(values):
                values[i] = value + epsilon
                plus = loss()
                values[i] = value - epsilon
                minus = loss()
                values[i] = value
                self.assertAlmostEqual(gradient[i], (plus - minus) / (2 * epsilon), delta=1e-8)

        check(x, result['input'])
        for layer, grad in zip(model, result['layers']):
            self.assertEqual(len(layer['weights']), len(grad['weights']))
            for values, gradient in zip(coordinates(layer), coordinates(grad)):
                check(values, gradient)

    def test_sgd_updates_all_layers_once_and_keeps_original_data(self):
        x, y, rate = [0.75, -0.4], 0.9, 0.12
        answer = evaluate('''
            let m = input.model;
            let next = N.train(m, input.x, input.y, input.rate);
            {original: m, step: next, gradient: N.gradients(m, input.x, input.y),
             after: N.predict(next.model, input.x)}
        ''', model=deepcopy(MODEL), x=x, y=y, rate=rate)
        self.assertEqual(answer['original'], MODEL)
        next_model, gradient = answer['step']['model'], answer['gradient']
        for key in ('prediction', 'loss'):
            self.assertEqual(answer['step'][key], gradient[key])
        self.assertEqual(len(next_model), len(MODEL))
        for old, updated, grad in zip(MODEL, next_model, gradient['layers']):
            self.assertEqual(updated['activation'], old['activation'])
            for row, new, slope in zip(coordinates(old), coordinates(updated), coordinates(grad)):
                self.assertEqual(new, [v - rate * d for v, d in zip(row, slope)])
        self.assertLess(abs(answer['after'] - y), abs(answer['step']['prediction'] - y))

    def test_relu_inactive_and_origin_convention_and_softsign_output(self):
        for x in (-2, 0, 2):
            with self.subTest(x=x):
                result = evaluate('N.gradients([N.dense([[1]], [0], "relu")], [input.x], 1)', x=x)
                self.assertEqual(result['input'], [1 if x > 0 else 0])
        soft = evaluate('N.gradients([N.dense([[1]], [0], "softsign")], [-1], 0.5)')
        self.assertEqual(soft['prediction'], -0.5)
        self.assertEqual(soft['input'], [-0.25])
        self.assertEqual(soft['layers'], [{'weights': [[0.25]], 'bias': [-0.25]}])

    def test_square_gradients_and_frozen_feature_transfer(self):
        result = evaluate('''
            let basis = N.dense([[1,1],[1,-1]], [0,0], "square");
            let m = [basis, N.dense([[0.25,-0.25]], [0])];
            let step = N.train(m, [1,1], 2, 0.03125, plasticity=[0,1]);
            {values:N.batch(m, [[-3,2],[0,1],[0.5,1.5]]),
             grad:N.gradients(m, [-0.75,2], 0.5),
             zero:N.gradients([N.dense([[1]],[0],"square")], [0], 1),
             basis:basis, step:step, after:N.predict(step.model, [1,1])}
        ''')
        # ((x+y)^2 - (x-y)^2)/4 = xy. The loss derivative is -2 here.
        self.assertEqual(result['values'], [-6, 0, 0.75])
        self.assertEqual(result['grad']['input'], [-4, 1.5])
        self.assertEqual(result['grad']['layers'][0]['bias'], [-1.25, -2.75])
        self.assertEqual(result['zero']['input'], [0])
        self.assertEqual(result['step']['model'][0], result['basis'])
        self.assertEqual(result['after'], 1.53125)
        with self.assertRaises(LanguageError):
            evaluate('N.predict([N.dense([[1]],[0],"square")],[1e200])')

    def test_shape_numeric_activation_and_rate_checks_including_reloaded_models(self):
        invalid = [
            'N.dense([], [])', 'N.dense([[]], [0])', 'N.dense([[1], [2, 3]], [0, 0])',
            'N.dense([[0]], [])', 'N.dense([[true]], [0])', 'N.dense([[1]], [false])',
            'N.dense([[1]], [0], "unknown")', 'N.predict([], [0])',
            'N.predict([N.dense([[1]], [0])], [])',
            'N.predict([N.dense([[1]], [0])], ["not numeric"])',
            'N.predict([N.dense([[1], [2]], [0, 0])], [1])',
            'N.predict([N.dense([[1]], [0]), N.dense([[1, 2]], [0])], [1])',
            'N.predict([{weights: [[1]], bias: [0]}], [1])',
            'N.predict([{weights: [[1]], bias: [0], activation: "linear", extra: true}], [1])',
            'N.predict([{weights: [[1]], bias: [0], activation: "bad"}], [1])',
            'N.predict([{weights: [[1]], bias: [0], activation: "linear"}], [1, 2])',
            'N.train([N.dense([[1]], [0])], [1], 2, 0)',
            'N.train([N.dense([[1]], [0])], [1], 2, -0.1)',
            'N.gradients([N.dense([[1]], [0])], [1], true)',
        ]
        for expression in invalid:
            with self.subTest(expression=expression), self.assertRaises(LanguageError):
                evaluate(expression)

    def test_online_demo_source_cli_and_image_with_default_budget(self):
        source = DEMO.read_text(encoding='utf-8')
        self.assertEqual(analyze(source)['diagnostics'], [])
        ev = Evaluator()
        answer = ev.run(source)
        self.assertLess(ev.steps, 30000)
        self.assertAlmostEqual(answer['before'], 0.1)
        self.assertAlmostEqual(answer['after'], 0.5500070581277072)
        self.assertEqual(answer['target'], 0.5)
        self.assertEqual(Evaluator().run(load_executable(compile_executable(source))), answer)
        run = subprocess.run([sys.executable, '-B', '-m', 'chaos', 'run', str(DEMO),
                              '--config', ':memory:'], cwd=ROOT, check=True,
                             timeout=30, capture_output=True, text=True)
        self.assertEqual(json.loads(run.stdout), answer)

    def test_resume_json_model_from_read_only_signal_port(self):
        rows = [(0.5, -0.8, 1), (0, 0.5, 0.2), (-0.6, 0.7, 0.1)]
        seen = []

        def read(index, ctx):
            ctx.checkpoint()
            seen.append(index)
            return rows[index]

        registry = Registry()
        registry.register_tool(signal_tool(read, count=len(rows), width=3))
        program = IMPORT + '''
            import "std/feedback" as F;
            fn step(ctx) {
              let [x, y, target] = tool("signal.read", ctx.turn - 1);
              let r = N.train(ctx.state, [x, y], target, 0.1);
              process_step(r.model, r.loss)
            }
            (await F.run(step, input.model, input.limit, offset=input.offset)).state
        '''
        with Framework(':memory:', settings=Settings(':memory:'), registry=registry) as app:
            app.create_project('net', source=program, capabilities=['signal.read'])

            def run(model, limit, offset=0):
                args = {'model': model, 'limit': limit, 'offset': offset}
                return app.start('net', 1, args, mode='source').result(10)

            full = run(MODEL, 3)
            resumed = run(json.loads(json.dumps(run(MODEL, 1))), 2, 1)
        self.assertEqual(full, resumed)
        self.assertNotEqual(full, MODEL)
        self.assertEqual(seen, [0, 1, 2, 0, 1, 2])
