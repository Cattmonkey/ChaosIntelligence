"""Independent checks on the simulated meter study and the exported report."""
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.cognition_study import ARMS, EPISODE, EVOLVE, FORECAST, HERE, RUN, report, study
from tests.test_synthesis_study import run_recipe


def choose(controller, signals):
    node = controller['tree']
    path = []
    while 'signal' in node:
        key = node['signal']
        path.append(dict(signal=key, value=signals[key]))
        node = node['yes' if signals[key] else 'no']
    return node['route'], path


def scores(controller, rows):
    return [row['scores'][choose(controller, row['signals'])[0]] for row in rows]


class CognitionStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_only_disjoint_summaries_train_and_gate_each_mutation(self):
        seen = set()
        state = dict(schema=1, generation=0, tree=dict(route='abstain'))
        stages = self.data['stages']
        for step in stages:
            training, review = step['training'], step['review']
            self.assertEqual(step['parent'], state)
            for row in training + review:
                self.assertEqual(set(row), {'id', 'signals', 'scores'})
                self.assertNotIn(row['id'], seen)
                seen.add(row['id'])
                self.assertEqual(set(row['signals']), {'replaced', 'modern'})
                self.assertIn(row['scores'], [dict(fresh=f, inherit=-f, observe=9, abstain=0) for f in (10, -10)])
            candidate = step['candidate']
            self.assertEqual(step['trainingBefore'], sum(scores(state, training)))
            self.assertEqual(step['trainingAfter'], sum(scores(candidate, training)))
            self.assertGreater(step['trainingAfter'], step['trainingBefore'])
            before, after = scores(state, review), scores(candidate, review)
            self.assertEqual((step['before'], step['after']), (before, after))
            regressions = [i for i, v in enumerate(before) if after[i] < v]
            improvements = [i for i, v in enumerate(before) if after[i] > v]
            self.assertEqual((step['regressed'], step['improved']), (regressions, improvements))
            self.assertEqual(step['accepted'], bool(improvements) and not regressions)
            state = candidate if step['accepted'] else state
            self.assertEqual(step['state'], state)
        self.assertEqual(state, self.data['state'])
        self.assertEqual(len(seen), 22)
        self.assertEqual([(s['operation'], s['accepted']) for s in stages],
                         [('split', True), ('split', True), ('prune', False)])
        self.assertEqual((stages[-1]['before'], stages[-1]['after']), ([-10, 10], [9, 9]))
        for group in self.data['groups']:
            for t in group['trials']:
                self.assertNotIn(t['id'], seen)
                seen.add(t['id'])

    def test_frozen_tree_and_controls_trade_observations_for_accuracy(self):
        self.assertEqual(self.data['audit'], [-10, -4, -1, 0, 6, 8])
        original, inverted = self.data['groups']
        for a, b in zip(original['trials'], inverted['trials']):
            self.assertEqual(a['signals'], b['signals'])
            self.assertNotEqual(a['signed'], b['signed'])
            self.assertEqual(a['learned']['path'], b['learned']['path'])
        for group in self.data['groups']:
            self.assertEqual(len(group['trials']), 8)
            for arm in ARMS:
                exact = tried = queries = rejected = 0
                for t in group['trials']:
                    serial = int(t['id'].split('-')[1])

                    def target(x):
                        y = (serial+3)*x + 1 + serial%2
                        return y if t['signed'] else abs(y)

                    self.assertEqual(t['task']['name'], 'calibrate')
                    for key, xs in [('train', (1, 2, 3)), ('holdout', (-3, 5))]:
                        self.assertEqual(t['task'][key], [dict(input=x, expect=target(x)) for x in xs])
                    self.assertEqual(t['pool'], [4, -2])
                    self.assertEqual(t['expected'], list(map(target, self.data['audit'])))
                    run = t[arm]
                    route, path = choose(self.data['state'], t['signals']) if arm == 'learned' else (arm, [])
                    self.assertEqual((run['route'], run['path']), (route, path))
                    self.assertEqual(run['queries'], int(route == 'observe'))
                    self.assertEqual(run['tried'], 1+run['queries'])
                    self.assertLessEqual(run['tried'], t['budget'])
                    self.assertEqual([(r['input'], r['actual']) for r in run['history']],
                                     [(-2, target(-2))] if route == 'observe' else [])
                    if run['outcome'] == 'passed':
                        self.assertEqual(run['predicted'], [run_recipe(run['steps'], x) for x in self.data['audit']])
                    else:
                        self.assertEqual((run['outcome'], run['steps'], run['predicted']), ('rejected', None, None))
                    self.assertEqual(run['exact'], run['predicted'] == t['expected'])
                    exact += run['exact']
                    tried += run['tried']
                    queries += run['queries']
                    rejected += run['outcome'] == 'rejected'
                self.assertEqual(group['scores'][arm], dict(exact=exact, tried=tried, queries=queries, rejected=rejected))
            self.assertEqual([group['scores'][arm]['exact'] for arm in ARMS],
                             [4 if group['reversed'] else 8, 4, 4, 8])
            self.assertEqual([group['scores'][arm]['queries'] for arm in ARMS], [4, 0, 0, 8])

    def test_compiled_evolution_and_offline_report(self):
        for source in (EPISODE, EVOLVE, RUN, FORECAST, (HERE/'cognition-report.chaos').read_text(encoding='utf-8')):
            self.assertFalse(analyze(source)['diagnostics'])
        image = load_executable(compile_executable(format_source(EVOLVE)))
        for step in self.data['stages']:
            args = dict(state=step['parent'], training=step['training'], review=step['review'])
            replay = Evaluator().run(image, {'input': args})
            self.assertEqual(replay, {k: v for k, v in step.items() if k not in ('parent', 'training', 'review')})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'study.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            body = path.read_text(encoding='utf-8')
            for marker in ('学到的结构', '采纳与否决', '原有关联', '关联反转', 'ui-network-node',
                           '总分从 0 提高到 18', 'data-tab', 'data-sort', 'connect-src'):
                self.assertIn(marker, body)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), body)
