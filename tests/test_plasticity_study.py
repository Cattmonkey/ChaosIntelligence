"""Check learned readouts and baselines using scalar arithmetic outside Chaos."""
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.plasticity_study import BASELINES, CREATE, HERE, LEARN, PREDICT, READOUT, report, study


def scalar(model, point):
    layer, = model
    weights, = layer['weights']
    assert layer['activation'] == 'linear' and len(weights) == len(point) == 2
    return sum(a*x for a, x in zip(weights, point)) + layer['bias'][0]


def infer(state, name, point):
    route, modules = state['routes'][name], state['modules']
    value = scalar(modules[route['left']], point)
    if route['right'] is not None:
        value += route['sign']*scalar(modules[route['right']], point)
    return value


class PlasticityStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study = study()

    def test_each_update_only_appends_and_all_earlier_readouts_replay(self):
        stages, points = self.study['stages'], self.study['audit']
        self.assertEqual(len(set(map(tuple, points))), 6)
        self.assertEqual([s['result']['operation'] for s in stages],
                         ['grow', 'grow', 'compose', 'reuse', 'compose', 'residual', 'capacity'])
        prior = self.study['initial']
        self.assertEqual((prior['modules'], prior['routes'], prior['capacity']), ([], {}, 3))
        for stage in stages:
            result = stage['result']
            state = result['state']
            old_count = len(prior['modules'])
            self.assertEqual(state['modules'][:old_count], prior['modules'])
            self.assertEqual({k: state['routes'][k] for k in prior['routes']}, prior['routes'])
            self.assertEqual(state['generation'], len(state['routes']))
            self.assertEqual(result['updates'], (len(state['modules'])-old_count)*4)
            name = stage['task']['name']
            if result['accepted']:
                self.assertEqual(result['errors'], [0, 0, 0])
                self.assertEqual(state['routes'], {**prior['routes'], name: result['route']})
                for row in stage['task']['train']+stage['task']['holdout']:
                    self.assertEqual(infer(state, name, row['x']), row['y'])
            else:
                self.assertEqual(result['reason'], 'capacity')
                self.assertEqual((state, result['route'], result['errors']), (prior, None, []))
            predicted = {k: [infer(state, k, x) for x in points] for k in state['routes']}
            self.assertEqual(stage['predictions']['shared'], predicted)
            self.assertEqual(stage['active'], [list(range(len(state['modules'])))]*len(points))
            prior = state
        self.assertEqual([m[0]['weights'][0] for m in prior['modules']], [[1, 0], [0, 1], [0, 0.5]])
        self.assertEqual(sum(1 + (r['right'] is not None) for r in prior['routes'].values()), 9)

    def test_targets_metrics_and_single_model_baselines_at_every_stage(self):
        stages, points = self.study['stages'], self.study['audit']
        expected, separate = {}, {}
        for i, stage in enumerate(stages, 1):
            a, b = stage['weights']
            task, models = stage['task'], stage['controls']
            samples = task['train'] + task['holdout']
            self.assertEqual(len(set(map(tuple, points+[r['x'] for r in samples]))), 6+4+3)
            for row in samples:
                self.assertEqual(row['y'], a*row['x'][0]+b*row['x'][1])
            name = task['name']
            expected[name] = [a*x+b*y for x, y in points]
            separate[name] = [scalar(models['independent'], x) for x in points]
            latest = [scalar(models['overwrite'], x) for x in points]
            self.assertEqual(separate, expected)
            self.assertEqual(latest, expected[name])
            predictions = stage['predictions']
            self.assertEqual(predictions['independent'], separate)
            self.assertEqual(predictions['overwrite'], dict.fromkeys(expected, latest))
            self.assertEqual(predictions['frozen'], dict.fromkeys(expected, expected['x']))
            for arm, values in predictions.items():
                correct = [k for k in expected if values.get(k) == expected[k]]
                self.assertEqual(stage['scores'][arm]['correct'], correct)
            for arm, size, steps in [('independent', i, i*4), ('frozen', 1, 4), ('overwrite', 1, i*4),
                                     ('shared', len(stage['result']['state']['modules']), [4,8,8,8,8,12,12][i-1])]:
                score = stage['scores'][arm]
                self.assertEqual((score['models'], score['totalUpdates']), (size, steps))
        self.assertEqual(expected, self.study['expected'])
        self.assertEqual([len(stages[-1]['scores'][k]['correct'])
                          for k in ('shared','independent','overwrite','frozen')], [6, 7, 1, 2])

    def test_zero_budget_and_hidden_saturation(self):
        parent = self.study['stages'][1]['result']['state']
        total, blend, tight, loose = self.study['checks']
        self.assertEqual([c['result']['reason'] for c in self.study['checks']],
                         ['accepted', 'budget', 'holdout', 'accepted'])
        for case in self.study['checks']:
            result = case['result']
            self.assertEqual((case['budget'], result['updates']), (0, 0))
            self.assertEqual(result['state']['modules'], parent['modules'])
            if not result['accepted']:
                self.assertEqual((result['state'], case['predicted']), (parent, None))
        self.assertEqual(total['predicted'], [x+y for x, y in self.study['audit']])
        self.assertEqual(blend['result']['errors'], [])
        self.assertEqual(tight['task']['train'], loose['task']['train'])
        self.assertEqual(tight['result']['route'], loose['result']['route'])
        self.assertEqual(tight['result']['errors'], [1, 1, 0])
        self.assertEqual(loose['result']['errors'], [0, 0, 0])
        self.assertEqual(loose['expected'], [max(-3, min(x, 3)) for x, y in self.study['audit']])
        self.assertEqual(loose['predicted'], [x for x, y in self.study['audit']])
        self.assertEqual(sum(y != z for y, z in zip(loose['expected'], loose['predicted'])), 2)

    def test_compiled_residual_and_interactive_export(self):
        for source in (CREATE, LEARN, BASELINES, PREDICT, READOUT, (HERE/'plasticity-report.chaos').read_text()):
            self.assertFalse(analyze(source)['diagnostics'])
        image = load_executable(compile_executable(format_source(LEARN)))
        prior, residual = self.study['stages'][4:6]
        params = dict(state=prior['result']['state'], task=residual['task'],
                      budget=self.study['budget'], rate=self.study['rate'])
        self.assertEqual(Evaluator().run(image, {'input': params}), residual['result'])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'check.html'
            self.assertEqual(report(self.study, path)['kind'], 'report')
            body = path.read_text(encoding='utf-8')
            for marker in ('模块连接', '生长过程', '四组对照', '零预算与反例', '容量已满', '限幅 ±3',
                           'M1 + M3', 'ui-network-node', 'data-sort', 'data-tab', 'connect-src'):
                self.assertIn(marker, body)
            with self.assertRaises(FileExistsError):
                report(self.study, path)
            self.assertEqual(path.read_text(encoding='utf-8'), body)
