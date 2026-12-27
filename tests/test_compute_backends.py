"""Host-bound compute ports. Aer is optional and all providers stay local."""
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
import math
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from chaos import (Evaluator, ExtensionContext, Framework, LanguageError, Registry, ResourceLimit,
                   Settings, compile_executable, load_executable)
from chaos.compute_backends import qiskit_tool, signal_tool
from chaos.ide_language import analyze
from examples.feedback.run_backends import _hybrid_phase, _rotation, run_aer, run_hybrid, run_readout, source


def context(checkpoint=lambda: None):
    return ExtensionContext('test', 1, 'tool', math.inf, checkpoint, lambda: False)


def register(spec):
    registry = Registry()
    registry.register_tool(spec)
    return Framework(':memory:', registry=registry, settings=Settings(':memory:'))


class SignalBackend(unittest.TestCase):
    def test_recorded_features_match_native_training_and_holdout(self):
        main = source('online-readout.chaos')
        files = {'readout.chaos': source('readout.chaos')}
        self.assertEqual(run_readout(), Framework.evaluate(main, files=files))
        for entry in ('recorded-readout.chaos', 'sample-bell.chaos', 'hybrid.chaos'):
            src = source(entry)
            self.assertEqual(analyze(src, files={entry: src, **files}, file=entry,
                                     entry=entry)['diagnostics'], [])

    def test_recorded_readout_in_executable_reads_every_row_once_and_in_order(self):
        seen = []

        def read(index, ctx):
            ctx.checkpoint()
            seen.append(index)
            return (index, index / 2, index / 4)

        files = {'readout.chaos': source('readout.chaos')}
        main = source('recorded-readout.chaos')
        image = compile_executable(main, files=files)
        spec = signal_tool(read, count=20, width=3)
        with register(spec) as app:
            app.create_project('stream', source=main, files=files, capabilities=[spec.name])
            result = app.start_executable('stream', 1, image).result(10)
        self.assertEqual(seen, list(range(20)))
        self.assertEqual(result['training']['weights'], result['holdout']['weights'])

    def test_registration_is_not_an_implicit_grant(self):
        read = Mock(return_value=[3])
        spec = signal_tool(read, count=1, width=1)
        self.assertEqual((spec.name, spec.effect), ('signal.read', 'read'))
        with register(spec) as app:
            app.create_project('denied', source='tool("signal.read", 0)')
            self.assertEqual(app.start('denied', 1, None, mode='source').wait(5)['status'], 'failed')
        read.assert_not_called()

    def test_reader_rejects_bad_coordinates_and_bounds(self):
        read = Mock()
        spec = signal_tool(read, count=1, width=1)
        for index in (-1, 1, 0.0, True):
            with self.subTest(index=index), self.assertRaises(LanguageError):
                spec.handler(index, context())
        read.assert_not_called()
        for invalid in ([], [1, 2], ['x'], [True], [math.inf], [math.nan], [10**500], '0'):
            read.return_value = invalid
            with self.subTest(row=invalid), self.assertRaises(LanguageError):
                spec.handler(0, context())
        read.return_value = [2]
        row = spec.handler(0, context())
        row[0] = 99
        self.assertEqual(read.return_value, [2])
        read.side_effect = ResourceLimit('stop')
        with self.assertRaises(ResourceLimit):
            spec.handler(0, context())


class QuantumBackend(unittest.TestCase):
    def setUp(self):
        self.result = SimpleNamespace(job_id='id', backend_name='mock', success=True,
                                      results=[SimpleNamespace(success=True, shots=4)],
                                      get_counts=Mock(return_value={'01': 4}))
        self.job = Mock()
        self.job.in_final_state.return_value = self.job.done.return_value = True
        self.job.result.return_value = self.result
        self.job.job_id.return_value = 'id'
        self.backend = SimpleNamespace(name='mock', run=Mock(return_value=self.job))
        self.request = {'circuit': 'demo', 'shots': 4}

    def port(self, max_shots=4):
        circuit = Mock()
        circuit.copy.return_value.num_clbits = 2
        with patch('chaos.compute_backends._compile_qasm', return_value={'demo': circuit}):
            return qiskit_tool(self.backend, circuits={'demo': 'host source'}, max_shots=max_shots)

    def test_request_shape_and_host_authority(self):
        spec = self.port()
        self.assertEqual((spec.name, spec.effect), ('quantum.sample', 'write'))
        with register(spec) as app:
            app.create_project('denied', source='tool("quantum.sample", input)', capabilities=[])
            self.assertEqual(app.start('denied', 1, self.request, mode='source').wait(5)['status'], 'failed')
        for change in ({'qasm': 'extra'}, {'circuit': 'other'}, {'shots': 0}, {'shots': -1},
                       {'shots': 5}, {'shots': True}, {'shots': 4.0}):
            with self.subTest(change=change), self.assertRaises(LanguageError):
                spec.handler({**self.request, **change}, context())
        self.backend.run.assert_not_called()
        self.assertEqual(spec.handler(self.request, context())['counts'], {'01': 4})

    def test_shots_share_one_atomic_budget_even_when_runs_overlap(self):
        spec = self.port()

        def sample(_):
            try:
                return spec.handler(self.request, context())['shots']
            except LanguageError as exc:
                self.assertIn('budget', exc.message)
                return 0

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(sample, range(8))), 4)
        self.backend.run.assert_called_once()

    def test_budget_stop_before_submission_and_while_polling(self):
        spec = self.port()
        stop = ResourceLimit('timeout')
        checkpoint = Mock(side_effect=[None, stop])
        with self.assertRaises(ResourceLimit):
            spec.handler(self.request, context(checkpoint))
        self.backend.run.assert_not_called()
        checkpoint = Mock(side_effect=[None, None, stop])
        with self.assertRaises(ResourceLimit):
            spec.handler(self.request, context(checkpoint))
        self.job.cancel.assert_called_once()
        self.job.result.assert_not_called()

    def test_failed_provider_does_not_retry_or_report_private_details(self):
        self.backend.run.side_effect = RuntimeError('private provider detail')
        spec = self.port()
        with self.assertRaises(LanguageError) as exc:
            spec.handler(self.request, context())
        self.assertNotIn('private', str(exc.exception))
        with self.assertRaisesRegex(LanguageError, 'budget'):
            spec.handler(self.request, context())
        self.backend.run.assert_called_once()

    def test_malformed_receipts_and_failed_jobs_never_report_success(self):
        for field, value in [('success', False), ('backend_name', 'other'), ('job_id', 'other'),
                             ('results', []), ('results', [SimpleNamespace(success=False, shots=4)]),
                             ('results', [SimpleNamespace(success=True, shots=3)])]:
            with self.subTest(field=field, value=value), patch.object(self.result, field, value):
                with self.assertRaises(LanguageError):
                    self.port().handler(self.request, context())
        for bad in ({'10': 3}, {'10': 5, '11': -1}, {'1x': 4}, {'1': 4}, {'11': 4.0},
                    {'01': True, '11': 3}, [{'00': 4}], {}):
            self.result.get_counts.return_value = bad
            with self.subTest(counts=bad), self.assertRaises(LanguageError):
                self.port().handler(self.request, context())
        self.job.done.return_value = False
        self.job.result.reset_mock()
        with self.assertRaises(LanguageError):
            self.port().handler(self.request, context())
        self.job.result.assert_not_called()

    def test_running_job_is_cancelled_when_run_stops(self):
        polling = Event()
        self.job.in_final_state.side_effect = lambda: polling.set() or False
        self.job.cancel.side_effect = RuntimeError('remote cancellation declined')
        spec = self.port()
        with register(spec) as app:
            app.create_project('p', source='tool("quantum.sample", input)', capabilities=[spec.name])
            run = app.start('p', 1, self.request, mode='source')
            self.assertTrue(polling.wait(5))
            run.cancel()
            self.assertEqual(run.wait(5)['status'], 'cancelled')
        self.job.cancel.assert_called_once()
        self.job.result.assert_not_called()

    @unittest.skipUnless(all(find_spec(name) for name in
                             ('qiskit', 'qiskit_qasm3_import', 'qiskit_aer')), 'optional Aer runtime')
    def test_real_aer_samples_both_dynamic_circuits(self):
        from qiskit_aer import AerSimulator

        with self.assertRaises(ValueError):
            qiskit_tool(AerSimulator(), circuits={'invalid': 'OPENQASM 3.0; qubit[1] q;'},
                        max_shots=5)
        data = run_aer()
        for key, keys in [('bell-1', {'00', '01'}), ('bell-0', {'10', '11'})]:
            sample = data[key]
            self.assertAlmostEqual(sample['observedZero'], sample['idealZero'])
            receipt = sample['receipt']
            self.assertEqual((receipt['circuit'], receipt['shots']), (key, 1024))
            self.assertEqual(set(receipt['counts']), keys)
            self.assertEqual(sum(receipt['counts'].values()), 1024)
            self.assertTrue(receipt['jobId'])


class HybridReadout(unittest.TestCase):
    def test_classical_training_reuses_receipts_and_blind_inference_tracks_counts(self):
        # No optional packages. Deliberately change counts for one opaque key.
        image = load_executable(compile_executable(source('hybrid.chaos')))
        zeros = {'a': 96, 'b': 4, 'c': 69, 'd': 31, 'e': 50}
        requests = []

        def sample(name, request):
            self.assertEqual(name, 'quantum.sample')
            self.assertEqual(request['shots'], 100)
            key = request['circuit']
            requests.append(key)
            return {**request, 'counts': {'0': zeros[key], '1': 100 - zeros[key]}}

        def run(**values):
            return Evaluator(tool_handler=sample).run(image, {'input': {**values, 'shots': 100}})

        labels = [{'key': k, 'target': y / 8} for k, y in zip(zeros, (1, 7, 3, 5, 4))]
        trained = run(phase='fit', labels=labels)
        self.assertEqual(requests, list(zeros))
        zeros.clear()
        outputs = []
        for count in (85, 15):
            zeros['f'] = count
            row, = run(phase='predict', model=trained['model'], circuits=['f'])
            self.assertEqual(row['feature'], (count - 50) / 50)
            self.assertEqual(row['before'], 0.5)
            self.assertNotIn('target', row)
            outputs.append(row['after'])
        self.assertLess(outputs[0], 0.35)
        self.assertGreater(outputs[1], 0.65)
        with self.assertRaises(LanguageError):
            run(phase='fit', labels=[])
        self.assertEqual(requests[-2:], ['f', 'f'])

    @unittest.skipUnless(all(find_spec(name) for name in
                             ('qiskit', 'qiskit_qasm3_import', 'qiskit_aer')), 'optional Aer runtime')
    def test_disjoint_aer_catalogs_fresh_jobs_and_holdout_error(self):
        from qiskit_aer import AerSimulator
        from chaos import RunFailed

        backend = AerSimulator()
        only_train = qiskit_tool(backend, circuits={'a': _rotation(1)}, max_shots=100)
        with patch.object(backend, 'run') as submit:
            with self.assertRaisesRegex(RunFailed, 'Unknown quantum circuit'):
                _hybrid_phase(only_train, {'phase': 'fit', 'shots': 100,
                                           'labels': [{'key': 'f', 'target': 0.25}]})
            submit.assert_not_called()

        phases = []

        def audited_phase(spec, request):
            phases.append(request)
            return _hybrid_phase(spec, request)

        with patch('examples.feedback.run_backends._hybrid_phase', audited_phase):
            data = run_hybrid()
        train, predict = phases
        self.assertEqual(set(predict), {'phase', 'model', 'circuits', 'shots'})
        self.assertEqual(predict['model'], data['model'])
        self.assertTrue(set(predict['circuits']).isdisjoint(row['key'] for row in train['labels']))
        rows = data['calibration'] + data['holdout']
        self.assertEqual(len({row['receipt']['jobId'] for row in rows}), 7)
        for row in rows:
            receipt = row['receipt']
            self.assertEqual(receipt['shots'], 4096)
            counts = receipt['counts']
            feature = (counts['0'] - counts['1']) / 4096
            self.assertEqual(feature, row['x'][0] if 'x' in row else row['feature'])
            target = row['target'] if 'target' in row else row['y']
            self.assertAlmostEqual(feature, math.cos(math.pi * target), delta=0.08)
        self.assertEqual([r['target'] for r in data['holdout']], [0.25, 0.75])
        self.assertEqual(data['holdoutMse']['before'], 0.0625)
        mse = sum((r['after'] - r['target']) ** 2 for r in data['holdout']) / 2
        self.assertEqual(data['holdoutMse']['after'], mse)
        self.assertLess(mse, 0.005)
