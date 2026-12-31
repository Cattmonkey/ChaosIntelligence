"""Check goal selection, reuse, held-out predictions and delayed credit independently."""

from pathlib import Path
import tempfile
import unittest

from chaos import compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.growth_study import (
    ASSESS,
    AUDIT,
    BLIND,
    CHANNELS,
    CREATE,
    DEMAND,
    EXAMS,
    EXPLORE,
    HERE,
    LIMIT,
    PREDICT,
    PROBES,
    PROPOSE,
    RETEST,
    STEP,
    TRAIN,
    USE,
    VALUE,
    lesson,
    report,
    study,
)


def reference(name, point):
    x, y = point
    return {
        'energy': x**2,
        'load': x**2 + y,
        'risk': (x**2 + y) ** 2,
        'auxiliary': y**2,
        'total': x + y,
    }[name]


class GrowthStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_free_choice_and_disjoint_samples(self):
        points = [*TRAIN, *(x for group in EXAMS for x in group), *AUDIT, *DEMAND]
        self.assertEqual(len(points), len(set(points)))
        for key, trials in self.data['arms'].items():
            splits = (EXAMS[0], EXAMS[2]) if key == 'skip' else EXAMS
            self.assertEqual(len(trials), len(splits))
            for t, exam in zip(trials, splits):
                r = t['decision']
                self.assertLessEqual(r['tried'], LIMIT)
                names = CHANNELS if key == 'free' else [r['name']]
                self.assertEqual(
                    t['rows'],
                    [
                        dict(x=list(x), signals={name: reference(name, x) for name in names})
                        for x in TRAIN
                    ],
                )
                if not r['accepted']:
                    self.assertIsNone(t['audit'])
                    self.assertFalse(t['requests'])
                    continue
                name = r['name']
                self.assertEqual(
                    t['requests'],
                    [dict(name=name, tests=[dict(x=list(x), y=reference(name, x)) for x in exam])],
                )
                expected = [reference(name, x) for x in AUDIT]
                self.assertEqual(
                    t['audit'], dict(expected=expected, observed=expected, passed=True)
                )
        free = self.data['arms']['free']
        self.assertEqual([t['decision']['name'] for t in free], list(CHANNELS))
        known = []
        for t in free:
            r = t['decision']
            gaps = {}
            for name in CHANNELS:
                if name not in known:
                    gaps[name] = min(
                        sum(
                            abs(reference(name, x) - (reference(base, x) if base else 0))
                            for x in TRAIN
                        )
                        for base in [None, *known]
                    )
            self.assertEqual(r['gaps'], gaps)
            self.assertEqual(min(gaps, key=gaps.get), r['name'])
            known.append(r['name'])
            self.assertEqual(self.data['retained'][t['decision']['name']], t['audit'])

    def test_same_final_task_with_different_prior_functions(self):
        arms = self.data['arms']
        graph = arms['free'][-1]['decision']['state']['nodes']
        self.assertEqual(
            [(n['name'], n['parents']) for n in graph],
            [('energy', []), ('load', ['energy']), ('risk', ['load'])],
        )
        self.assertEqual([n['activation'] for n in graph], ['square', 'linear', 'square'])
        outcomes = {k: trials[-1]['decision']['reason'] for k, trials in arms.items()}
        self.assertEqual(
            outcomes, dict(free='accepted', skip='accepted', reset='training', other='budget')
        )
        direct = arms['skip'][-1]['decision']
        self.assertEqual((direct['operation'], direct['parents']), ('construct', ['energy']))
        self.assertEqual(direct['subgoals'], [['energy', 1, 1]])
        self.assertEqual(arms['skip'][-1]['audit'], arms['free'][-1]['audit'])
        self.assertLess(arms['free'][-1]['decision']['tried'], direct['tried'])
        for key, trials in arms.items():
            final = trials[-1]['decision']
            self.assertEqual(final['name'], 'risk')
            prior = [] if key == 'reset' else trials[-2]['decision']['state']['nodes']
            self.assertEqual(final['state']['nodes'][: len(prior)], prior)
            if key == 'reset':
                self.assertFalse(final['state']['nodes'])
            if key == 'other':
                self.assertEqual([n['name'] for n in prior], ['auxiliary', 'total'])

    def test_indirect_is_not_direct_and_drift_does_not_punish_ancestors(self):
        for v in self.data['before'].values():
            self.assertEqual((v['uses'], v['hits'], v['transfers'], v['score']), (0, 0, 0, 0))
        for key, branch in self.data['demand'].items():
            self.assertEqual(len(branch['log']), len(DEMAND))
            outcomes = []
            for i, (x, event) in enumerate(zip(DEMAND, branch['log'])):
                expected = reference('risk', x)
                delta = int(key == 'shift' and i in (4, 5))
                outcomes.append(not delta)
                self.assertEqual(event['sample'], dict(name='risk', x=list(x), y=expected + delta))
                self.assertEqual(event['prediction'], expected)
                self.assertEqual(event['correct'], not delta)
                self.assertCountEqual(event['credited'], [] if delta else CHANNELS)
                scores = event['stats']
                hits = sum(outcomes)
                for parent in ['energy', 'load']:
                    v = scores[parent]
                    self.assertEqual(
                        (v['uses'], v['hits'], v['transfers'], v['score']), (0, 0, hits, hits)
                    )
                v = scores['risk']
                self.assertEqual((v['uses'], v['hits'], v['transfers']), (i + 1, hits, 0))
                self.assertEqual(v['recent'], outcomes[-4:])
                self.assertEqual(v['score'], 2 * hits - len(outcomes))

    def test_blind_goal_depends_on_past_use_but_its_labels_do_not(self):
        d = self.data['promotion']
        pool = [*TRAIN, *(x for batch in EXAMS for x in batch), USE, *PROBES, *BLIND, *RETEST]
        self.assertEqual(len(pool), len(set(pool)))
        self.assertEqual(d['probes'], list(map(list, PROBES)))
        self.assertEqual(d['sample'], dict(x=list(USE), y=sum(USE), name='total'))
        self.assertEqual(d['feedback']['credited'], ['total'])
        self.assertEqual(d['tests'], [dict(x=[x, y], y=(x**2 + x + y) ** 2) for x, y in BLIND])
        expected = [(x**2 + x + y) ** 2 for x, y in RETEST]
        self.assertEqual(d['expected'], expected)
        initial = d['lessons'][-1]['decision']['state']
        self.assertEqual([n['name'] for n in initial['nodes']], ['energy', 'auxiliary', 'total'])
        baseline, updated = d['baseline'], d['updated']
        for arm, partner in [(baseline, 'auxiliary'), (updated, 'total')]:
            goal = arm['goal']
            self.assertEqual(goal['parents'], ['energy', partner])
            self.assertEqual(goal['activation'], 'square')
            self.assertEqual(goal['sources'], [['energy', partner, 1]])
            self.assertEqual(arm['decision']['goal'], goal)
        veto = baseline['decision']
        self.assertEqual(veto['reason'], 'holdout')
        self.assertEqual(
            veto['errors'], [abs((x**2 + y**2) ** 2 - (x**2 + x + y) ** 2) for x, y in BLIND]
        )
        self.assertEqual(veto['state']['nodes'], initial['nodes'])
        self.assertIsNone(baseline['observed'])
        adopted = updated['decision']
        self.assertEqual(adopted['reason'], 'accepted')
        self.assertEqual(adopted['errors'], [0] * len(BLIND))
        self.assertEqual(adopted['state']['nodes'][:-1], d['feedback']['state']['nodes'])
        self.assertEqual(adopted['state']['nodes'][-1]['name'], updated['goal']['name'])
        self.assertEqual(updated['observed'], expected)

    def test_executable_and_offline_export(self):
        for source in (
            CREATE,
            STEP,
            PREDICT,
            ASSESS,
            VALUE,
            PROPOSE,
            EXPLORE,
            (HERE / 'growth-report.chaos').read_text(encoding='utf-8'),
        ):
            self.assertFalse(analyze(source)['diagnostics'])
        compiled = load_executable(compile_executable(format_source(STEP)))
        control = self.data['arms']['free'][-1]
        prior = self.data['arms']['free'][1]['decision']['state']
        result = lesson(compiled, prior, CHANNELS, EXAMS[2])
        self.assertEqual(result, {k: control[k] for k in result})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'report.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            html = path.read_text(encoding='utf-8')
            for term in (
                '自主选课',
                '四组对照',
                '后续价值',
                '自主提案',
                'data-tab',
                'data-sort',
                'ui-network-node',
                'connect-src',
            ):
                self.assertIn(term, html)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), html)
