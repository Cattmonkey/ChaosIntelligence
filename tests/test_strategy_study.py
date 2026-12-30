"""Replay route decisions, candidate programs and independent sensor scores."""
from pathlib import Path
import tempfile
import unittest

from chaos import Framework, Settings, compile_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.strategy_study import ARMS, FIXED, FORECAST, HERE, ONLINE, report, study
from tests.test_synthesis_study import run_recipe


class StrategyStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_paired_tasks_have_three_disjoint_sample_sets(self):
        self.assertEqual(self.data['total'], 24)
        self.assertEqual(self.data['limit'], 4)
        self.assertEqual(self.data['audit'], [-10, -5, -1, 4, 7, 8, 12])
        for stream in self.data['streams']:
            self.assertEqual(len(stream['trials']), 12)
            for i, trial in enumerate(stream['trials']):
                m, b = 3+i%4, 1+i//4
                signed = stream['name'] == '切换' and 4 <= i < 8
                cap = 4*m+b if i%4 == 2 else None
                self.assertEqual((trial['turn'], trial['signed'], trial['ceiling']), (i+1, signed, cap))
                self.assertEqual(trial['library'], dict(prior=[['mul', m], ['add', b], ['abs']]))

                def target(x):
                    value = m*x+b if signed else abs(m*x+b)
                    return value if cap is None else min(value, cap)

                train = (-2, 0, 1, 2, 6) if cap else (1, 2, 3)
                holdout = (5, 6) if i%4 == 3 else (-3, 5)
                self.assertFalse(set(train) & set(holdout))
                self.assertFalse((set(train) | set(holdout)) & set(self.data['audit']))
                self.assertEqual(trial['task'], dict(name='sensor',
                    train=[dict(input=x, expect=target(x)) for x in train],
                    holdout=[dict(input=x, expect=target(x)) for x in holdout]))
                self.assertEqual(trial['expected'], list(map(target, self.data['audit'])))

    def check_run(self, trial, name):
        r = trial[name]
        self.assertEqual(r['tried'], len(r['trace']))
        self.assertLessEqual(r['tried'], r['plan']['budget'])
        self.assertTrue(1 <= r['plan']['budget'] <= self.data['limit'])
        if name != 'adaptive':
            self.assertEqual(r['plan'], dict(mode=name, budget=self.data['limit']))
        for i, node in enumerate(r['trace']):
            errors = sum(run_recipe(node['steps'], row['input']) != row['expect']
                         for row in trial['task']['train'])
            self.assertEqual(node['errors'], errors)
            if not errors:
                self.assertEqual(i+1, len(r['trace']))
        last = r['trace'][-1]
        if last['errors']:
            self.assertIn(r['outcome'], ('unresolved', 'exhausted'))
        else:
            passed = all(run_recipe(last['steps'], row['input']) == row['expect']
                         for row in trial['task']['holdout'])
            self.assertEqual(r['outcome'], 'passed' if passed else 'rejected')
        if r['outcome'] == 'passed':
            self.assertEqual(r['steps'], last['steps'])
            self.assertEqual(r['predicted'], [run_recipe(last['steps'], x) for x in self.data['audit']])
        else:
            self.assertIsNone(r['steps'])
            self.assertIsNone(r['predicted'])
        self.assertEqual(r['exact'], r['predicted'] == trial['expected'])

    def test_history_contains_only_executed_routes_and_no_audit_answers(self):
        for stream in self.data['streams']:
            for key in ('trials', 'reordered'):
                history = []
                for i, trial in enumerate(stream[key], 1):
                    a = trial['adaptive']
                    choice = a['plan']
                    self.assertEqual(choice['turn'], i)
                    self.assertEqual(a['trace'], trial[choice['mode']]['trace'][:choice['budget']])
                    for arm in ARMS:
                        self.check_run(trial, arm)
                    history.append(dict(mode=choice['mode'], budget=choice['budget'], tried=a['tried'],
                                        outcome=a['outcome']))
                    self.assertEqual(trial['policy'], dict(schema=1, turn=i, limit=4, history=history[-6:]))
        blind = self.data['streams'][1]['trials'][7]
        self.assertEqual(blind['inherit']['outcome'], 'passed')
        self.assertFalse(blind['inherit']['exact'])
        self.assertTrue(blind['fresh']['exact'])

    def test_reordering_and_accounting_are_separate(self):
        all_trials = []
        for stream in self.data['streams']:
            original = stream['trials']
            all_trials.extend(original)
            moved = stream['reordered']
            self.assertEqual(len(moved), 12)
            for a, b in zip(moved, [original[k+j] for k in (0, 4, 8) for j in (2, 1, 0, 3)]):
                for key in ('task', 'library', 'expected', 'inherit', 'fresh'):
                    self.assertEqual(a[key], b[key])
            self.check_scores(original, stream['scores'])
            self.check_scores(moved, stream['sensitivity'])
        self.check_scores(all_trials, self.data['scores'])
        changed = self.data['streams'][1]['reordered']
        self.assertTrue(any(t['adaptive']['outcome'] == 'exhausted' for t in changed))
        for a, b in zip(changed, changed[1:]):
            if a['adaptive']['outcome'] == 'exhausted' and a['adaptive']['tried'] < 4:
                self.assertEqual(b['adaptive']['plan']['budget'], 4)
                self.assertEqual(b['adaptive']['plan']['reason'], 'expand')

    def check_scores(self, trials, scores):
        for arm in ARMS:
            runs = [t[arm] for t in trials]
            summary = scores[arm]
            self.assertEqual(summary['exact'], sum(r['predicted'] == t['expected'] for r, t in zip(runs, trials)))
            self.assertEqual(summary['tried'], sum(len(r['trace']) for r in runs))
            self.assertEqual(summary['budget'], sum(r['plan']['budget'] for r in runs))
            self.assertEqual(summary['inherited'], sum(r['plan']['mode']=='inherit' for r in runs))
            self.assertEqual(summary['mistakes'], sum(r['steps'] is not None for r in runs)-summary['exact'])
            for status in ('rejected', 'exhausted', 'unresolved'):
                self.assertEqual(summary[status], sum(r['outcome'] == status for r in runs))

    def test_compiled_replay_and_no_overwrite_export(self):
        for src in (ONLINE, FIXED, FORECAST, (HERE/'strategy-report.chaos').read_text(encoding='utf-8')):
            self.assertFalse(analyze(src)['diagnostics'])
        trials = self.data['streams'][1]['trials']
        before, target = trials[6:8]
        args = dict(state=before['policy'], task=target['task'], library=target['library'], limit=4)
        image = compile_executable(format_source(ONLINE))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('demo', source=ONLINE, capabilities=[])
            replay = app.start_executable('demo', 1, image, args).result(45)
        self.assertEqual(replay['plan'], target['adaptive']['plan'])
        self.assertEqual(replay['policy'], target['policy'])
        self.assertEqual(replay['search']['trace'], target['adaptive']['trace'])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'strategy.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            body = path.read_text(encoding='utf-8')
            for label in ('成绩与代价', '稳定环境', '规则切换', '验收盲区', '改变顺序', '耗尽后扩容',
                          'data-tab', 'data-sort', 'connect-src'):
                self.assertIn(label, body)
            for a in self.data['scores'].values():
                self.assertIn(str(a['exact']) + ' / 24', body)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), body)
