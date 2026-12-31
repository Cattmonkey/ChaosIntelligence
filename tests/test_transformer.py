"""Cross-check the language encoder against an independent PyTorch module."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos import gpu_compute as gpu
from chaos.ide_language import analyze

IMPORTS = 'import "std/layers" as L; import "std/torch" as T;'
ENCODER = 'L.encoder(4, heads=2, hidden=5, causal=true, seed=13)'
ROOT = Path(__file__).resolve().parents[1]


class LayerContracts(unittest.TestCase):
    def test_local_initialization_ide_and_invalid_constructors(self):
        src = IMPORTS + 'let e=' + ENCODER + ';'
        with patch.object(gpu, '_load_torch', side_effect=AssertionError('unexpected backend')):
            same, other = Evaluator().run(src + '[e==' + ENCODER + ',e==' + ENCODER.replace('13','14') + ']')
            self.assertTrue(same)
            self.assertFalse(other)
            self.assertEqual({c['label'] for c in analyze(src + 'e.norm2.')['completions']},
                             {'kind','width','scale','bias','epsilon'})
            self.assertIn('heads=', {c['label'] for c in analyze(IMPORTS + 'L.encoder(4,')['completions']})
            for expr in ('L.encoder(4,heads=3)', 'L.encoder(64)', 'L.encoder(2,hidden=-1)',
                         'L.conv1d(2,3,[[1]],[0])', 'L.conv2d(1,2,2,3,[[1]],[0])',
                         'L.norm(2,[1],[1])', 'L.transpose(0, 2)'):
                with self.subTest(expr=expr), self.assertRaises(LanguageError):
                    Evaluator().run(IMPORTS + expr)

    def test_untrusted_reloaded_records_rejected_before_dispatch(self):
        block = Evaluator().run(IMPORTS + ENCODER)
        conv = dict(kind='conv1d', channels=1, kernel=2, weights=[[1,1]],
                    bias=[0], activation='linear', padding=0, stride=1)
        cases = [dict(block, width=True), dict(block, heads=3), dict(block, causal=1),
                 dict(block, extra=1), dict(block, kind=[]), dict(block, qkv=block['project']),
                 dict(block, project=dict(block['project'], activation='relu')),
                 dict(block, expand=dict(block['expand'], activation='square')),
                 dict(block, reduce=dict(block['reduce'], weights=[[1]]*4)),
                 dict(block, norm1=dict(block['norm1'], epsilon=1e-50)),
                 dict(block, norm2=dict(block['norm2'], kind='other')),
                 dict(block, norm1=dict(block['norm1'], scale=[0,0,False,0])),
                 dict(conv, stride=False), dict(conv, padding=-1), dict(conv, channels=3),
                 dict(conv, activation='square'),
                 dict(conv, kind='conv2d', height=2, width=3),
                 dict(kind='transpose', rows=2, columns=3)]
        with patch.object(gpu, 'run', side_effect=AssertionError('entered worker')):
            for layer in cases:
                with self.subTest(layer=layer), self.assertRaises(LanguageError) as caught:
                    Evaluator().run(IMPORTS + 'T.features([input],[[1,2,3,4]])', {'input':layer})
                self.assertEqual(caught.exception.code, 'gpu_error')

    def test_attention_and_hidden_budgets_are_cumulative(self):
        # Use a two-feature block with wide hidden projections so that the
        # hidden bound trips independently of the attention-score bound.
        block = Evaluator().run(IMPORTS + 'L.encoder(2)')
        block['expand'].update(weights=[[0,0]]*256, bias=[0]*256)
        block['reduce']['weights'] = [[0]*256]*2
        attn = dict(kind='attention', width=1, heads=1, causal=True)
        e = Evaluator(step_limit=100000)
        e.suspension.begin()
        try:
            for layer, count, text in ((attn, 9, '注意力'), (block, 17, '前馈')):
                with self.subTest(text=text), self.assertRaisesRegex(LanguageError, text):
                    gpu.torch_dense(e, [layer,layer], [[0]*256]*count, batch=True, features=True)
            self.assertEqual(e.suspension.compute_operations, 0)
        finally:
            e.suspension.finish()

    def test_nested_parameters_are_snapshotted_and_stripped_of_mutability(self):
        m = Evaluator().run(IMPORTS + ENCODER)
        e = Evaluator()
        e.suspension.begin()
        try:
            job = gpu.torch_dense(e, [m], [[0]*8], batch=True, features=True)
            m['qkv']['weights'][0][0] = 19
            m['norm2']['scale'][0] = 0
            layer = job.runner.iterator.gi_frame.f_locals['payload']['layers'][0]
            self.assertNotEqual(layer.qkv.weights[0][0], 19)
            self.assertEqual(layer.norm2.scale[0], 1)
            with self.assertRaises(TypeError):
                layer.norm2.scale[0] = 42
        finally:
            e.suspension.finish()


class TransformerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        probe = Evaluator().run('await gpu_devices()')
        if probe['backend'] != 'torch':
            raise unittest.SkipTest('optional PyTorch backend unavailable')
        cls.devices = ['cpu'] + [d for d in ('mps', 'cuda') if probe[d]]

    def test_native_encoder_matches_module_and_all_gradients(self):
        import torch
        model = Evaluator().run(IMPORTS + ENCODER)
        xs = [[0.1,1,-0.4,2, 2,1,0,-1, -0.3,-1,0.9,0],
              [-0.1,2,3,1, 0.9,0,-2,0.7, 0.2,-1,0.3,2]]
        seed = [xs[1], xs[0]]
        with torch.random.fork_rng(devices=[]):
            ref = torch.nn.TransformerEncoderLayer(4, 2, 5, dropout=0, activation='gelu',
                                                    batch_first=True, norm_first=True, dtype=torch.float64)
        groups = {'qkv': (ref.self_attn.in_proj_weight, ref.self_attn.in_proj_bias),
                  'project': (ref.self_attn.out_proj.weight, ref.self_attn.out_proj.bias),
                  'expand': (ref.linear1.weight, ref.linear1.bias), 'reduce': (ref.linear2.weight, ref.linear2.bias),
                  'norm1': (ref.norm1.weight, ref.norm1.bias), 'norm2': (ref.norm2.weight, ref.norm2.bias)}
        mapping = {(group, name): p for group, pair in groups.items()
                   for name, p in zip(('scale' if group.startswith('norm') else 'weights', 'bias'), pair)}
        with torch.no_grad():
            for (group, name), p in mapping.items():
                p.copy_(torch.tensor(model[group][name], dtype=p.dtype))
        x = torch.tensor(xs, dtype=torch.float64, requires_grad=True)
        mask = torch.ones((3,3), dtype=torch.bool).triu(1)
        y = ref(x.reshape(2,3,4), src_mask=mask).reshape(2,12)
        y.backward(torch.tensor(seed, dtype=y.dtype))
        def close(got, want):
            torch.testing.assert_close(torch.tensor(got, dtype=want.dtype), want, atol=4e-5, rtol=4e-5)
        source = IMPORTS + 'await T.backward([input.model],input.x,input.seed,device=input.device)'
        bundle = load_executable(compile_executable(source))
        for device in self.devices:
            with self.subTest(device=device):
                g = Evaluator().run(bundle, {'input':dict(device=device, model=model, x=xs, seed=seed)})
                close(g['input'], x.grad)
                close(g['values'], y)
                self.assertEqual(set(g['layers'][0]), set(groups))
                for (group, name), p in mapping.items():
                    close(g['layers'][0][group][name], p.grad)

    def test_update_every_parameter_and_reload_model(self):
        import torch
        src = IMPORTS + '''
          import "std/neural" as N;
          let m = [L.encoder(4,heads=2,seed=5), N.dense([[1,0,0,0,0,-1,0.5,0]],[0])];
          let x = [1,2,-1,0,0,1,-2,3];
          let g = await T.gradients(m,x,0,device=input);
          let step = await T.train(m,x,0,0.01,device=input);
          [m, g, step, x]
        '''
        for device in self.devices:
            with self.subTest(device=device):
                before, g, step, x = Evaluator().run(src, {'input':device})
                self.assertEqual(g['loss'], step['loss'])
                actual = json.loads(json.dumps(step['model'],allow_nan=False))
                expected = deepcopy(before)
                for name, grad in g['layers'][0].items():
                    for key, value in grad.items():
                        base = torch.tensor(expected[0][name][key])
                        expected[0][name][key] = (base - 0.01 * torch.tensor(value)).tolist()
                for name in ('norm1','norm2','qkv','project','expand','reduce'):
                    for key in g['layers'][0][name]:
                        torch.testing.assert_close(torch.tensor(actual[0][name][key]), torch.tensor(expected[0][name][key]))
                self.assertEqual(actual[0]['heads'], 2)
                y = Evaluator().run(IMPORTS + '(await T.predict(input.model,input.x,device="cpu")).prediction',
                                    {'input':dict(model=actual, x=x)})
                self.assertLess(abs(y), abs(step['prediction']))

    def test_feedback_example_and_layout(self):
        src = (ROOT / 'examples/torch-controller.chaos').read_text()
        self.assertFalse(analyze(src)['diagnostics'])
        # Five training and validation passes may include a cold GPU startup.
        result = Evaluator(timeout=120).run(load_executable(compile_executable(src)))
        self.assertEqual(result['accepted'], 2)
        self.assertEqual(result['rate'], 0.03125)
        self.assertAlmostEqual(result['errorBefore'], 1.0)
        self.assertAlmostEqual(result['errorAfter'], 0.04186, delta=0.001)
        self.assertAlmostEqual(result['prediction'], 0.99405, delta=0.001)
        for device in self.devices:
            with self.subTest(device=device):
                g = Evaluator().run(IMPORTS + '''
                  await T.backward([L.transpose(2,3)], [[1,2,3,4,5,6]], [[0,1,2,3,4,5]], device=input)
                ''', {'input':device})
                self.assertEqual(g['values'], [[1,4,2,5,3,6]])
                self.assertEqual(g['input'], [[0,2,4,1,3,5]])
                self.assertEqual(g['layers'], [{}])
                with self.assertRaisesRegex(LanguageError, 'Float32'):
                    Evaluator().run(IMPORTS + '''
                      await T.features([L.norm(2,[1,1],[0,0])],[[1e30,-1e30]], device=input)
                    ''', {'input':device})
