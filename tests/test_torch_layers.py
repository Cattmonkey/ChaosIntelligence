"""Independent numerical checks for composable std/layers operators."""
import json
import math
import unittest

from chaos import Evaluator, compile_executable, load_executable


IMPORTS = 'import "std/neural" as N; import "std/layers" as L; import "std/torch" as T;'


def attention(row, causal):
    """Three tokens of width four, split into two independent heads."""
    result = []
    for i in range(3):
        for h in (0, 2):
            vectors = [row[j + h:j + h + 2] for j in range(0, len(row), 4)]
            q = vectors[i]
            visible = vectors[:i + 1] if causal else vectors
            scores = [math.exp(sum(x*y for x, y in zip(q, k)) / math.sqrt(2)) for k in visible]
            result.extend(sum(w*v[d] for w, v in zip(scores, visible)) / sum(scores) for d in (0, 1))
    return result


def differences(fn, xs):
    """Central differences of a scalar objective, evaluated in host precision."""
    eps = 1e-5
    result = []
    for i, x in enumerate(xs):
        plus, minus = xs.copy(), xs.copy()
        plus[i], minus[i] = x + eps, x - eps
        result.append((fn(plus) - fn(minus)) / (2 * eps))
    return result


class TorchLayers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probe = Evaluator().run('await gpu_devices()')
        if probe['backend'] != 'torch':
            raise unittest.SkipTest('optional PyTorch backend unavailable')
        cls.devices = ['cpu'] + [d for d in ('mps', 'cuda') if probe[d]]

    def assertClose(self, actual, expected):
        if isinstance(expected, list):
            self.assertEqual(len(actual), len(expected))
            for x, y in zip(actual, expected):
                self.assertClose(x, y)
        else:
            self.assertAlmostEqual(actual, expected, delta=2e-5 * (1 + abs(expected)))

    def evaluate(self, source, device, **data):
        r = Evaluator().run(IMPORTS + source, {'input': dict(device=device, **data)})
        self.assertEqual(r['device'], 'cpu' if device == 'cpu' else device + ':0')
        self.assertEqual(r['backend'], 'torch')
        self.assertIsNone(r['fallbackReason'])
        return r

    def test_conv1d_channel_order_padding_stride_and_relu(self):
        source = '''
            let layer = L.conv1d(2, 2, [[2,-1,0,1],[1,1,0,-1]], [1,0], "relu",
                                 stride=2, padding=1);
            await T.backward([layer], [[1,2,3,4,5,6,7,8]], [[2,-1,1,7,8,3]], device=input.device)
        '''
        for device in self.devices:
            with self.subTest(device=device):
                g = self.evaluate(source, device)
                self.assertEqual(g['values'], [[5,9,9,0,0,4]])
                self.assertEqual(g['input'], [[-2,-2,1,5,2,0,-1,0]])
                self.assertEqual(g['layers'], [{'weights': [[2,-1,2,3],[12,0,24,0]], 'bias': [2,3]}])

    def test_conv2d_non_square_image_overlapping_gradients(self):
        source = '''
            let layer = L.conv2d(2, 2, 3, 2, [[1,2,3,4,5,6,7,8]], [0]);
            let xs = [[1,2,3,4,5,6, 6,5,4,3,2,1]];
            await T.backward([layer], xs, [[1,-2]], device=input.device)
        '''
        for device in self.devices:
            with self.subTest(device=device):
                g = self.evaluate(source, device)
                self.assertEqual(g['values'], [[134,118]])
                self.assertEqual(g['input'], [[1,0,-4,3,-2,-8,5,-4,-12,7,-6,-16]])
                self.assertEqual(g['layers'], [{'weights': [[-3,-4,-6,-7,-4,-3,-1,0]], 'bias': [-1]}])

    def test_norm_per_token_with_constant_token_and_affine_gradients(self):
        x, scale, bias = [3,3,3,0,1,2], [2,-1,0.5], [-1,0,1]
        seed = [1,2,-3,4,-1,2]
        def normalized(xs):
            values = []
            for token in (xs[:3], xs[3:]):
                centered = [v - sum(token)/3 for v in token]
                sd = math.sqrt(sum(v*v for v in centered)/3 + 0.125)
                values.extend(v/sd for v in centered)
            return values
        def forward(xs):
            return [v*a+b for v, a, b in zip(normalized(xs), scale*2, bias*2)]
        grad = differences(lambda xs: sum(v*w for v, w in zip(forward(xs), seed)), x)
        source = '''
            let layer = L.norm(3, [2,-1,0.5], [-1,0,1], epsilon=0.125);
            await T.backward([layer], [input.x], [input.seed], device=input.device)
        '''
        for device in self.devices:
            with self.subTest(device=device):
                g = self.evaluate(source, device, x=x, seed=seed)
                self.assertClose(g['values'], [forward(x)])
                self.assertClose(g['input'], [grad])
                self.assertClose(g['layers'][0]['scale'], [a*b for a, b in zip(seed[3:], normalized(x)[3:])])
                self.assertEqual(g['layers'][0]['bias'], [5,1,-1])

    def test_attention_multi_head_causal_prefix_and_input_gradient(self):
        x = [0.5,-1,1,0, 0.25,0,-0.5,1, -1,0.75,1,1]
        changed = x[:8] + [1,-2,2,-1]
        seed = [0,0,0,0, 1,-2,3,0.5, 0,0,0,0]
        source = '''
            let layer = L.attention(4, heads=2, causal=input.causal);
            await T.backward([layer], input.xs, input.seeds, device=input.device)
        '''
        for causal in (False, True):
            grad = differences(lambda xs: sum(v*w for v, w in zip(attention(xs, causal), seed)), x)
            for device in self.devices:
                with self.subTest(device=device, causal=causal):
                    g = self.evaluate(source, device, causal=causal, xs=[x, changed], seeds=[seed, [0]*12])
                    self.assertClose(g['values'], [attention(x, causal), attention(changed, causal)])
                    self.assertClose(g['input'], [grad, [0]*12])
                    self.assertEqual(g['layers'], [{}])
                    if causal:
                        self.assertEqual(g['values'][0][:8], g['values'][1][:8])
                        self.assertEqual(g['input'][0][8:], [0]*4)

    def test_mixed_model_trains_as_data_and_reloads_from_json_on_cpu(self):
        source = IMPORTS + '''
            let m = [L.conv1d(1, 2, [[0.5,0.5]], [0]), L.norm(2, [1,2], [0.25,0], epsilon=0.5),
                     L.attention(2, causal=true), N.dense([[1,0,0,-0.5]], [0])];
            let x = [0,1,2,3,4];
            let step = await T.train(m, x, 1, 0.01, device=input);
            let g = await T.gradients(m, x, 1, device=input);
            [m, step, g, (await T.predict(step.model, x, device=input)).prediction]
        '''
        image = load_executable(compile_executable(source))
        for device in self.devices:
            with self.subTest(device=device):
                before, step, grad, after = Evaluator().run(image, {'input': device})
                # Both tokens have the same normalized coordinates, so attention
                # returns each of them unchanged even with the causal mask.
                self.assertClose(step['prediction'], 0.25 - 2 / math.sqrt(3))
                self.assertClose(step['prediction'], grad['prediction'])
                self.assertLess(abs(after - 1), abs(grad['prediction'] - 1))
                model = json.loads(json.dumps(step['model'], allow_nan=False))
                self.assertEqual(len(model), 4)
                self.assertEqual([set(row) for row in grad['layers']],
                                 [{'weights','bias'}, {'scale','bias'}, set(), {'weights','bias'}])
                for old, new, g in zip(before, model, grad['layers']):
                    self.assertEqual(set(old), set(new))
                    for key, value in old.items():
                        if key not in g:
                            self.assertEqual(new[key], value)
                        elif key == 'weights':
                            self.assertClose(new[key], [[v - 0.01*d for v, d in zip(row, dr)]
                                                        for row, dr in zip(value, g[key])])
                        else:
                            self.assertClose(new[key], [v - 0.01*d for v, d in zip(value, g[key])])
                result = self.evaluate('await T.predict(input.m,[0,1,2,3,4],device=input.device)', 'cpu', m=model)
                self.assertClose(result['prediction'], after)
