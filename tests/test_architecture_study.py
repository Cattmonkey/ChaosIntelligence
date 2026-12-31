"""Verify the instruments, controls, predictions and routes in the architecture report."""

from pathlib import Path
import tempfile
import unittest

from chaos import compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.architecture_study import (
    ASSESS,
    AUDIT,
    CREATE,
    DEMAND,
    DESCRIBE,
    EXAMS,
    HERE,
    OPERATOR,
    PREDICT,
    PROBES,
    ROUTE_POINT,
    RUN,
    SHIFT_AFTER,
    STEP,
    TASKS,
    TRAIN,
    lesson,
    report,
    study,
)


def reference(name, point):
    x, y = point
    return {
        'a': x**2,
        'b': y**2,
        'c': x if x > 0 else 0,
        'd': y if y > 0 else 0,
        'e': x**2 + (y if y > 0 else 0),
        'f': y**2 + (x if x > 0 else 0),
    }[name]


class ArchitectureStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_identical_conditions_disjoint_samples(self):
        points = [
            *TRAIN,
            *(p for group in EXAMS.values() for p in group),
            *AUDIT,
            ROUTE_POINT,
            *PROBES,
            *(p for _, p in DEMAND),
        ]
        self.assertEqual(len(points), len(set(points)))
        for arm in ('sequence', 'isolated'):
            trials = self.data[arm]
            self.assertEqual([t['job']['name'] for t in trials], list(TASKS))
            for t in trials:
                name = t['job']['name']
                self.assertEqual(
                    t['job']['train'], [dict(x=list(x), y=reference(name, x)) for x in TRAIN]
                )
                r = t['decision']
                self.assertLessEqual(r['tried'], r['plan']['budget'])
                self.assertEqual(r['tried'], (r['candidates'] + 2) // 3)
                if not r['accepted']:
                    self.assertFalse(t['requests'])
                    self.assertIsNone(t['audit'])
                    continue
                self.assertEqual(
                    t['requests'], [[dict(x=list(x), y=reference(name, x)) for x in EXAMS[name]]]
                )
                expected = [reference(name, x) for x in AUDIT]
                self.assertEqual(
                    t['audit'], dict(expected=expected, observed=expected, passed=True)
                )
        self.assertEqual(self.data['sequence'][0], self.data['isolated'][0])

    def test_strategy_and_independent_operator_calls(self):
        continuous = [t['decision'] for t in self.data['sequence']]
        cold = [t['decision'] for t in self.data['isolated']]
        self.assertEqual([r['accepted'] for r in continuous], [True] * 6)
        self.assertEqual([r['accepted'] for r in cold], [True] * 4 + [False] * 2)
        self.assertEqual(
            [r['operation'] for r in continuous],
            ['learn', 'rebind', 'learn', 'rebind', 'collaborate', 'collaborate'],
        )
        self.assertEqual({r['plan']['mode'] for r in continuous}, {'fresh', 'inherit'})
        self.assertGreater(len({r['plan']['budget'] for r in continuous}), 1)
        self.assertEqual({r['plan']['mode'] for r in cold}, {'fresh'})
        self.assertEqual([r['plan']['budget'] for r in cold], [cold[0]['plan']['budget']] * 6)
        probes = {p['id']: p for p in self.data['probes']}
        graph = self.data['branches']['clean']['snapshots'][0]['graph']
        self.assertEqual(set(probes), set(graph['specialists']))
        self.assertEqual(
            [o['tasks'] for o in graph['operators']], [['a', 'b'], ['c', 'd'], ['e', 'f']]
        )
        for op in graph['operators']:
            result = probes[op['id']]
            self.assertEqual(op['id'], continuous[TASKS.index(op['tasks'][0])]['operator'])
            self.assertEqual(op['id'], continuous[TASKS.index(op['tasks'][1])]['operator'])
            expected = []
            for x, y in PROBES:
                expected.append({'a': x * x, 'c': max(0, x), 'e': x + y}[op['tasks'][0]])
            self.assertEqual(result['points'], [list(p[: op['arity']]) for p in PROBES])
            self.assertEqual(result['outputs'], expected)

    def test_veto_changes_only_exam_label(self):
        last = self.data['sequence'][-1]
        veto = self.data['veto']
        self.assertEqual(last['job'], veto['job'])
        first, second = last['requests'][0]
        self.assertEqual(veto['requests'], [[first, dict(x=second['x'], y=second['y'] + 1)]])
        self.assertFalse(veto['decision']['accepted'])
        self.assertEqual(veto['decision']['reason'], 'holdout')
        for key in ('plan', 'tried'):
            self.assertEqual(last['decision'][key], veto['decision'][key])

    def test_late_requests_and_retention(self):
        branches = self.data['branches']
        checkpoint = self.data['sequence'][-1]['decision']['state']
        self.assertEqual(branches['frozen']['state'], checkpoint)
        for key, branch in branches.items():
            self.assertEqual(branch['snapshots'][0], branches['frozen']['snapshots'][0])
            self.assertEqual(len(branch['log']), len(DEMAND))
            for i, ((name, x), event) in enumerate(zip(DEMAND, branch['log']), 1):
                expected = reference(name, x)
                offset = int(key == 'shift' and i > SHIFT_AFTER and name == 'e')
                self.assertEqual(event['sample'], dict(name=name, x=list(x), y=expected + offset))
                self.assertEqual(event['prediction'], expected)
                self.assertEqual(event['correct'], not offset)
                if key == 'frozen' or offset:
                    self.assertEqual(event['credited'], [])
            for name in TASKS:
                expected = [reference(name, x) for x in AUDIT]
                self.assertEqual(
                    branch['retained'][name],
                    dict(expected=expected, observed=expected, passed=True),
                )
            for name, route in branch['routes'].items():
                self.assertEqual(route['value'], reference(name, ROUTE_POINT))
        self.assertEqual(
            branches['clean']['log'][:SHIFT_AFTER], branches['shift']['log'][:SHIFT_AFTER]
        )

    def test_feedback_changes_specialized_routes(self):
        parents = {'e': ['a', 'd'], 'f': ['b', 'c']}
        for key, branch in self.data['branches'].items():
            hits = {'e': [], 'f': []}
            snapshots = {s['count']: s['graph'] for s in branch['snapshots']}
            self.assertEqual(list(snapshots), [0, 8, 16, 24, 32])
            for i, event in enumerate(branch['log'], 1):
                name = event['sample']['name']
                if key != 'frozen':
                    hits[name].append(event['correct'])
                    if event['correct']:
                        self.assertEqual(event['credited'], parents[name] + [name])
                if i in snapshots:
                    graph = snapshots[i]
                    self.assertEqual(graph['events'], 0 if key == 'frozen' else i)
                    for link in graph['links']:
                        n = link['name']
                        outcomes = hits.get(n, [])
                        self.assertEqual(link['parents'], parents.get(n, []))
                        self.assertEqual(link['uses'], len(outcomes))
                        self.assertEqual(link['hits'], sum(outcomes))
                        self.assertEqual(link['active'], sum(outcomes[-4:]) >= 3)
            for name, route in branch['routes'].items():
                active = key == 'clean' or key == 'shift' and name == 'f'
                self.assertEqual(route['trace'], [name] if active else parents[name] + [name])
                self.assertEqual(route['waves'], [[name]] if active else [parents[name], [name]])
                final = snapshots[len(DEMAND)]
                roles = {link['name']: link['actor'] for link in final['links']}
                self.assertEqual(route['actors'], [roles[t] for t in route['trace']])
                self.assertEqual(roles[name] in final['teams'], active)

    def test_executable_and_offline_export(self):
        for source in (
            CREATE,
            STEP,
            OPERATOR,
            PREDICT,
            RUN,
            ASSESS,
            DESCRIBE,
            (HERE / 'architecture-report.chaos').read_text(encoding='utf-8'),
        ):
            self.assertFalse(analyze(source)['diagnostics'])
        compiled = load_executable(compile_executable(format_source(STEP)))
        control = self.data['sequence'][-1]
        prior = self.data['sequence'][-2]['decision']['state']
        result = lesson(compiled, prior, TASKS[-1])
        self.assertEqual(result, {k: control[k] for k in result})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'report.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            html = path.read_text(encoding='utf-8')
            for term in (
                '策略与算子',
                '协作演化',
                '验收与复测',
                'data-tab',
                'data-sort',
                'ui-network-node',
                'connect-src',
            ):
                self.assertIn(term, html)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), html)
