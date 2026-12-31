"""Real-device numerical and feedback contracts for std/torch."""
import json
import unittest

from chaos import (Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry,
                   Settings, ToolCall, compile_executable, load_executable)


IMPORTS = 'import "std/neural" as N; import "std/torch" as T;'


class TorchNeural(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probe = Evaluator().run('await gpu_devices()')
        if probe['backend'] != 'torch':
            raise unittest.SkipTest('optional PyTorch backend unavailable')
        cls.devices = ['cpu'] + [d for d in ('mps', 'cuda') if probe[d]]
        cls.default = probe['defaultDevice']

    def assertDataClose(self, actual, expected):
        if isinstance(expected, dict):
            self.assertEqual(set(actual), set(expected))
            for key, value in expected.items():
                self.assertDataClose(actual[key], value)
        elif isinstance(expected, list):
            self.assertEqual(len(actual), len(expected))
            for a, b in zip(actual, expected):
                self.assertDataClose(a, b)
        elif isinstance(expected, (int, float)):
            self.assertAlmostEqual(actual, expected, delta=1e-6 + 1e-5 * abs(expected))
        else:
            self.assertEqual(actual, expected)

    def assertResult(self, result, device, **expected):
        self.assertDataClose(result, dict(expected, backend='torch', dtype='float32',
                                          device='cpu' if device == 'cpu' else device + ':0',
                                          fallbackReason=None))

    def test_scalar_network_matches_pure_chaos_for_every_layer(self):
        source = IMPORTS + '''
            let m = [
              N.dense([[0.2, -0.3], [0.8, 0.4]], [-0.1, 0.3], "softsign"),
              N.dense([[0.5, 0.7], [-0.4, 0.9]], [0.3, 0.1], "relu"),
              N.dense([[0.6, -0.5]], [0.2])
            ];
            let x = [0.75, -0.4];
            let p = await T.predict(m, x, device=input);
            let g = await T.gradients(m, x, 0.8, device=input);
            let s = await T.train(m, x, 0.8, 0.2, device=input);
            {pred: p, grad: g, step: s, refGrad: N.gradients(m, x, 0.8),
             refStep: N.train(m, x, 0.8, 0.2), after: N.predict(s.model, x)}
        '''
        for device in self.devices:
            with self.subTest(device=device):
                r = Evaluator().run(source, {'input': device})
                self.assertResult(r['pred'], device, prediction=r['refGrad']['prediction'])
                self.assertResult(r['grad'], device, **r['refGrad'])
                self.assertResult(r['step'], device, **r['refStep'])
                self.assertLess(abs(r['after'] - 0.8), abs(r['pred']['prediction'] - 0.8))

    def test_square_features_gradients_and_update_match_chaos(self):
        source = IMPORTS + '''
            let m = [N.dense([[1,1],[1,-1]], [0,0], "square"),
                     N.dense([[0.25,-0.25]], [0])];
            let x = [-0.75, 2];
            let xs = [x, [0,0], [1.5,2]];
            [await T.batch(m, xs, device=input), N.batch(m, xs),
             await T.gradients(m, x, 0.5, device=input), N.gradients(m, x, 0.5),
             await T.train(m, x, 0.5, 0.0078125, device=input), N.train(m, x, 0.5, 0.0078125)]
        '''
        for device in self.devices:
            with self.subTest(device=device):
                p, values, g, gradient, s, step = Evaluator().run(source, {'input': device})
                self.assertResult(p, device, prediction=values)
                self.assertResult(g, device, **gradient)
                self.assertResult(s, device, **step)

    def test_saturated_softsign_preserves_the_small_local_derivative(self):
        source = IMPORTS + '''
            let m = [N.dense([[1]], [0], "softsign"), N.dense([[1e8]], [0])];
            let g = await T.gradients(m, [1e8], 0, device=input);
            [g.input, N.gradients(m, [1e8], 0).input]
        '''
        for device in self.devices:
            with self.subTest(device=device):
                actual, expected = Evaluator().run(source, {'input': device})
                self.assertGreater(expected[0], 0.99)
                self.assertDataClose(actual, expected)

    def test_batch_mean_loss_gradients_features_and_simultaneous_update(self):
        source = IMPORTS + '''
            let h = N.dense([[1,-1],[-1,1]], [0,0], "relu");
            let m = [h, N.dense([[0.25,0.5]], [0.125])];
            let xs = [[1,0],[0,2],[0.5,0.5]];
            let ys = [1,0.5,1.125];
            let f = await T.features([h], xs, device=input);
            let g = await T.batch(m, xs, targets=ys, device=input);
            let s = await T.batch(m, xs, targets=ys, rate=0.75, device=input);
            [f, g, s, await T.batch(m, xs, device=input)]
        '''
        # Errors -5/8, 5/8, -1. ReLU's derivative at zero is zero.
        predictions = [0.375, 1.125, 0.125]
        layers = [{'weights': [[-5/96, 0], [0, 5/24]], 'bias': [-5/96, 5/48]},
                  {'weights': [[-5/24, 5/12]], 'bias': [-1/3]}]
        inputs = [[-5/96, 5/96], [-5/48, 5/48], [0, 0]]
        model = [{'weights': [[1 + 5/128, -1], [-1, 1 - 5/32]],
                  'bias': [5/128, -5/64], 'activation': 'relu'},
                 {'weights': [[0.40625, 0.1875]], 'bias': [0.375], 'activation': 'linear'}]
        for device in self.devices:
            with self.subTest(device=device):
                f, g, s, p = Evaluator().run(source, {'input': device})
                self.assertResult(f, device, values=[[1, 0], [0, 2], [0, 0]])
                self.assertResult(g, device, prediction=predictions, loss=19/64,
                                  layers=layers, input=inputs)
                self.assertResult(s, device, prediction=predictions, loss=19/64, model=model)
                self.assertResult(p, device, prediction=predictions)

    def test_separate_heads_chain_gradients_across_task_boundaries(self):
        source = IMPORTS + '''
            let encoder = [N.dense([[1],[-1]], [0,0], "softsign")];
            let head = [N.dense([[0.5, -0.25]],[1])];
            let xs = [[-1], [2]];
            let ys = [0, 1];
            let features = await T.features(encoder, xs, device=input);
            let top = await T.batch(head, features.values, targets=ys, device=input);
            let bottom = await T.backward(encoder, xs, top.input, device=input);
            let full = await T.batch([encoder[0],head[0]], xs, targets=ys, device=input);
            [bottom, full, features.values, top.layers[0]]
        '''
        for device in self.devices:
            with self.subTest(device=device):
                bottom, full, values, layer = Evaluator().run(source, {'input': device})
                self.assertResult(bottom, device, values=values, input=full['input'], layers=full['layers'][:1])
                self.assertDataClose(layer, full['layers'][1])

    def test_compiled_feedback_can_resume_with_only_json_data(self):
        source = IMPORTS + '''
            import "std/feedback" as F;
            async fn learn(ctx) {
              let s = await T.train(ctx.state, [1], 1, 0.25);
              process_step(s.model, s.device)
            }
            let last = await F.run(learn, input, 2);
            [last.state, last.output, N.predict(last.state, [1])]
        '''
        image = load_executable(compile_executable(source))
        model = [{'weights': [[0]], 'bias': [0], 'activation': 'linear'}]
        for expected in (0.75, 0.9375):
            model, device, prediction = Evaluator().run(image, {'input': model})
            self.assertEqual(device, self.default)
            self.assertAlmostEqual(prediction, expected)
            model = json.loads(json.dumps(model, allow_nan=False))

    def test_agent_tool_can_train_and_return_a_portable_model(self):
        registry = Registry()
        def choose(request, context):
            context.checkpoint()
            if request.step == 1:
                return ToolCall('calibrate', request.input)
            return Final(request.history[-1]['output'])

        registry.register_provider(ProviderSpec('offline', choose))
        source = IMPORTS + '''
            async fn calibrate(xs: List) -> Record {
              let initial = [N.dense([[0]], [0])];
              await T.batch(initial, xs, targets=[-1,1], rate=1)
            }
            agent worker {provider:"offline", tools:[]};
            let fit = agent_tool("calibrate", calibrate, input_type="List", output_type="Record");
            let trained = await agent_bind(worker, [fit])([[-1],[1]]);
            [trained.device, N.predict(trained.model,[3])]
        '''
        with Framework(registry=registry, settings=Settings(':memory:')) as app:
            app.create_project('calibration', source=source, capabilities=[])
            actual = app.start('calibration', 1, None, mode='source').result(15)
            self.assertEqual(actual, [self.default, 3.0])

    def test_nonfinite_intermediate_loss_gradient_or_update_is_rejected(self):
        cases = [
            'T.predict([N.dense([[1]], [0], "square")], [1e20]',
            'T.predict([N.dense([[-1e30]], [0], "relu")], [1e30]',
            'T.gradients([N.dense([[1]], [0])], [1e25], 0',
            'T.gradients([N.dense([[0]], [0])], [1e30], 1e12',
            'T.train([N.dense([[0]], [0])], [1e20], 1, 1e20',
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(LanguageError) as caught:
                Evaluator().run(IMPORTS + 'await ' + case + ', device="cpu")')
            self.assertEqual(caught.exception.code, 'gpu_error')
            self.assertIn('Float32', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
