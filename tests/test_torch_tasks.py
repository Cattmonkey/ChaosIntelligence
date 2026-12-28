"""Cold task and editor contracts. These tests never need PyTorch installed."""
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, gpu_compute as gpu
from chaos.ide_language import analyze
from chaos.language import Node, ResourceLimit
from chaos.suspension import TaskCancelled


IMPORT = 'import "std/torch" as T;'
MODEL = 'let m = [{weights:[[1]], bias:[0], activation:"linear"}];'


class TorchTaskTests(unittest.TestCase):
    def test_no_import_on_analysis_compile_or_abandoned_task(self):
        script = f'''
import sys
from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze
source = {IMPORT + MODEL!r} + 'let t = T.predict(m,[2]); let state=task_info(t).state; cancel(t); [state,task_info(t).state]'
assert not analyze(source)['diagnostics']
assert Evaluator().run(load_executable(compile_executable(source))) == ['created','cancelled']
assert 'torch' not in sys.modules
'''
        subprocess.run([sys.executable, '-B', '-c', script], check=True, timeout=20)

    def test_immutable_snapshot_and_mixed_quota(self):
        e = Evaluator()
        e.suspension.begin()
        try:
            model = [dict(weights=[[3]], bias=[0.5], activation='relu')]
            inputs, seed = [[7]], [[2]]
            job = gpu.torch_dense(e, model, inputs, batch=True, features=True, upstream=seed)
            model[0]['weights'][0][0] = model[0]['bias'][0] = -1
            inputs[0][0] = seed[0][0] = -1
            def inspect(payload, event):
                self.assertEqual(payload['layers'], ((((3.0,),), (0.5,), 'relu'),))
                self.assertEqual(payload['inputs'], ((7.0,),))
                self.assertEqual(payload['upstream'], ((2.0,),))
                return {'device': 'test'}
            with patch.object(gpu, 'run', side_effect=inspect):
                wait = Node(('await', Node(('literal', job))))
                self.assertEqual(e.suspension.drive(e._s_evaluate(wait, e.env)), {'device': 'test'})
            for _ in range(gpu.MAX_OPERATIONS - 1):
                gpu.gpu_devices(e)
            with self.assertRaises(ResourceLimit):
                gpu.torch_dense(e, model, [1])
        finally:
            e.suspension.finish()

    def test_missing_dependency_and_strict_devices(self):
        with patch.object(gpu, '_load_torch', return_value=None):
            for device in ('auto', 'gpu', 'cpu', 'mps', 'cuda'):
                with self.subTest(device=device), self.assertRaisesRegex(LanguageError, 'PyTorch.*std/neural') as ctx:
                    Evaluator().run(IMPORT + MODEL + f'await T.predict(m,[1],device="{device}")')
                self.assertEqual(ctx.exception.code, 'gpu_error')
            self.assertEqual(Evaluator().run('import "std/neural" as N;' + MODEL + 'N.predict(m,[2])'), 2)
        with patch.object(gpu, '_load_torch', return_value=object()), \
                patch.object(gpu, '_availability', return_value=(False, False)) as probe, \
                patch('chaos.torch_ops.execute', return_value={'device': 'cpu', 'prediction': 2}) as execute:
            source = IMPORT + MODEL + 'await T.predict(m,[2],device=input)'
            explicit = Evaluator().run(source, {'input': 'cpu'})
            self.assertIsNone(explicit['fallbackReason'])
            probe.assert_not_called()
            self.assertEqual(Evaluator().run(source, {'input': 'auto'})['fallbackReason'], 'no_gpu')
            for requested in ('mps', 'cuda', 'gpu'):
                with self.assertRaisesRegex(LanguageError, 'GPU'):
                    Evaluator().run(source, {'input': requested})
            self.assertEqual(execute.call_count, 2)

    def test_reject_before_worker_dispatch(self):
        cases = [
            'torch_dense([], [1])', 'torch_dense(m, [1], batch=1)',
            'torch_dense(m, [[1]], features=true)', 'torch_dense(m, [1], upstream=[[1]])',
            'torch_dense(m, [[1]], batch=true, features=true, target=[2])',
            'torch_dense(m, [1], target=[1])', 'torch_dense(m, [true])',
            'torch_dense(m, [1e100])', 'torch_dense(m,[1],device="metal")',
            'T.predict([{weights:[[1]],bias:[0],activation:"unknown"}],[1])',
            'T.predict([{weights:[[1]],bias:[0],activation:"linear",extra:0}],[1])',
            'T.predict([{weights:[[1],[1]],bias:[0,1],activation:"linear"}],[1])',
            'T.predict([{weights:[[1]],bias:[],activation:"linear"}],[1])',
            'T.predict(map(fn(i){m[0]},range(33)), [1])',
            'T.predict(m, [1,2])', 'T.batch(m, [[1],[2,3]])',
            'T.batch(m, [[1]], targets=[])', 'T.batch(m, [[1]], targets=[true])',
            'T.batch(m, [[1]], rate=0.01)', 'T.batch(m, [[1]], targets=[1], rate=1e-50)',
            'T.backward(m, [[1]], [[1,2]])', 'T.backward(m, [[1],[2]], [[1]])',
            'T.backward(m, [[1]], [[false]])',
        ]
        with patch.object(gpu, 'run', side_effect=AssertionError('worker should not run')):
            for case in cases:
                with self.subTest(case=case), self.assertRaises(LanguageError) as ctx:
                    Evaluator().run(IMPORT + MODEL + case)
                self.assertEqual(ctx.exception.code, 'gpu_error', case)

    def test_total_numeric_budget_and_output_bound(self):
        layer = dict(weights=[[1] * 100], bias=[0], activation='linear')
        wide = dict(weights=[[1]] * 101, bias=[0] * 101, activation='linear')
        e = Evaluator(step_limit=100000)
        e.suspension.begin()
        try:
            with self.assertRaisesRegex(LanguageError, '10000'):
                gpu.torch_dense(e, [layer], [[0]*100]*99, batch=True)
            with self.assertRaisesRegex(LanguageError, '10000'):
                gpu.torch_dense(e, [wide], [[0]]*100, batch=True, features=True)
            with self.assertRaisesRegex(LanguageError, '10000'):
                gpu.torch_dense(e, [wide], [[0]]*97, batch=True, features=True, upstream=[[1]*101]*97)
            self.assertEqual(e.suspension.compute_operations, 0)
        finally:
            e.suspension.finish()

    def test_cancelled_worker_drains_and_releases_accelerator(self):
        event = threading.Event()
        def worker(torch, payload, target, check):
            self.assertEqual(target, 'cuda:0')
            event.set()
            check()
        with patch.object(gpu, '_load_torch', return_value=object()), \
                patch.object(gpu, '_availability', return_value=(True, False)), \
                patch.object(gpu, '_synchronize') as sync, \
                patch('chaos.torch_ops.execute', side_effect=worker):
            with self.assertRaises(TaskCancelled):
                gpu.run({'operation':'dense','device':'auto'}, event)
            sync.assert_called_once()
            self.assertFalse(gpu._DEVICE_LOCKS['cuda'].locked())

    def test_ide_follows_task_shape_without_matching_function_names(self):
        def hints(prefix):
            return {item['label'] for item in analyze(prefix + 'out.')['completions']}
        common = {'backend', 'device', 'dtype', 'fallbackReason'}
        for expr, results in [
            ('T.predict(m,[1])', {'prediction'}),
            ('T.train(m,[1],0,0.2)', {'prediction','loss','model'}),
            ('T.gradients(m,[1],0)', {'prediction','loss','layers','input'}),
            ('T.features(m,[[1]])', {'values'}),
            ('T.backward(m,[[1]],[[2]])', {'values','input','layers'}),
            ('torch_dense(m,[[1]],batch=true,target=[2],rate=0.1)', {'prediction','loss','model'}),
        ]:
            with self.subTest(expr=expr):
                self.assertEqual(hints(IMPORT + MODEL + 'let out=await spawn(' + expr + ');'), common | results)
        self.assertEqual(hints('fn torch_dense()->Task {gpu_devices()};let out=await torch_dense();'),
                         {'backend','version','cpu','cuda','mps','devices','defaultDevice'})
        self.assertEqual(hints(IMPORT + 'let f=T.train;' + MODEL + 'let out=await f(m,[1],1,1);'),
                         common | {'prediction','loss','model'})
        self.assertEqual(hints('fn work()->Task {gpu_devices()};let out=await work();'),
                         {'backend','version','cpu','cuda','mps','devices','defaultDevice'})
