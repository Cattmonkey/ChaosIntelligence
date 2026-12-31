"""Verify the simulated course, learned weights and independent readouts."""
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from examples.feedback.consolidation_study import HOLDOUT, PROBES, REVIEW
from examples.feedback.structure_study import EXPLORE, HERE, TRAIN, report, study


def output(bank, name, point):
    def network(index):
        values = point
        for layer in bank['modules'][index]:
            values = [b+sum(w*x for w, x in zip(row, values))
                      for row, b in zip(layer['weights'], layer['bias'])]
            if layer['activation'] == 'square':
                values = [v*v for v in values]
            else:
                assert layer['activation'] == 'linear'
        return values[0]
    r = bank['routes'][name]
    a = network(r['left'])
    return a if r['right'] is None else a+r['sign']*network(r['right'])


class StructureStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study()

    def test_replay_and_disjoint_observations(self):
        data = self.data
        self.assertEqual([r['reason'] for r in data['timeline']], [
            'accepted', 'holdout', 'accepted', 'accepted', 'capacity', 'compacted', 'accepted', 'blocked'])
        self.assertEqual(sum(r['updates'] for r in data['timeline']), 20)
        self.assertEqual(len(data['audit']), 12)
        points = [*TRAIN, *HOLDOUT, *PROBES, *REVIEW, *data['audit']]
        for name, w, f in [('fault', data['arms']['expanded'], lambda x, y: x*y),
                           ('shift', data['transfer'], lambda x, y: x*y+x)]:
            for r in w['rows']:
                self.assertEqual(r['signals'], {name: f(*r['x'])})
                points.append(r['x'])
            for r in w['tests'][name]:
                self.assertEqual(r['y'], f(*r['x']))
                points.append(r['x'])
        self.assertEqual(len(points), len(set(map(tuple, points))))

    def test_five_arms_use_only_training_data_for_search(self):
        arms = self.data['arms']
        prior = self.data['prior']['bank']
        self.assertEqual([a['decision']['reason'] for a in arms.values()],
                         ['accepted', 'capacity', 'training', 'training', 'holdout'])
        self.assertEqual(arms['full']['capacity'], prior['capacity'])
        self.assertEqual([r['signals']['fault'] for r in arms['blind']['rows']], [0]*len(TRAIN))
        self.assertEqual([r['x'] for r in arms['blind']['rows']], list(map(list, TRAIN)))
        for key, arm in arms.items():
            r = arm['decision']
            self.assertEqual(arm['calls'], ['fault'] if key in ('expanded', 'mismatch') else [])
            self.assertEqual(r['accepted'], key == 'expanded')
            if key != 'blind':
                self.assertEqual(arm['rows'], arms['expanded']['rows'])
            if key != 'mismatch':
                self.assertEqual(arm['tests'], arms['expanded']['tests'])
            if key == 'cold':
                self.assertEqual(r['state']['bank']['routes'], {})
            elif key != 'expanded':
                self.assertEqual(r['state']['bank'], prior)
        success, veto = (arms[k]['decision'] for k in ('expanded','mismatch'))
        self.assertEqual(success['errors'], [0, 0])
        self.assertEqual(veto['errors'], [0, 1])
        for key in ('name', 'architecture', 'tried', 'updates'):
            self.assertEqual(success[key], veto[key])
        self.assertEqual(success['architecture']['activation'], 'square')
        terms = zip(success['architecture']['sources'], success['architecture']['weights'])
        self.assertEqual({s['task']: w for s, w in terms}, {'diff': -.25, 'blend': .25})

    def test_zero_gradient_transfer_and_all_measured_outputs(self):
        data = self.data
        learned = data['arms']['expanded']['decision']['state']['bank']
        prior = data['prior']['bank']
        self.assertEqual(learned['modules'][:-1], prior['modules'])
        self.assertEqual(len(learned['modules']), learned['capacity'])
        baseline = data['transfer']['baseline']
        self.assertEqual((baseline['accepted'], baseline['reason'], baseline['updates']),
                         (False, 'capacity', 0))
        self.assertEqual(baseline['state']['bank'], prior)
        transfer = data['transfer']['decision']
        self.assertEqual((transfer['accepted'], transfer['operation'], transfer['updates']),
                         (True, 'compose', 0))
        final = transfer['state']['bank']
        self.assertEqual(learned['modules'], final['modules'])
        for name, r in learned['routes'].items():
            self.assertEqual(r, final['routes'][name])
            if name in prior['routes']:
                self.assertEqual(r, prior['routes'][name])
        for i, (x, y) in enumerate(data['audit']):
            self.assertEqual({k: ys[i] for k, ys in data['targets'].items()},
                             dict(diff=x-y, x=x, blend=x+y, heavy=x+2*y, fault=x*y, shift=x*y+x))
        for n, (key, bank) in enumerate([('before', prior), ('learned', learned), ('final', final)], 4):
            measured = data['measurements'][key]
            self.assertEqual(len(measured['passed']), n)
            self.assertCountEqual(measured['passed'], bank['routes'])
            for name in bank['routes']:
                actual = [output(bank, name, p) for p in data['audit']]
                self.assertEqual(actual, data['targets'][name])
                self.assertEqual(actual, measured['values'][name])
                self.assertEqual(measured['hits'][name], len(data['audit']))

    def test_search_compilation_and_portable_report(self):
        code = (HERE/'structure-report.chaos').read_text(encoding='utf-8')
        for source in (code, EXPLORE):
            self.assertFalse(analyze(source)['diagnostics'])
        compiled = load_executable(compile_executable(format_source(EXPLORE)))
        arm = self.data['arms']['expanded']
        values = dict(state=self.data['prior'], rows=arm['rows'], tests=arm['tests'], capacity=arm['capacity'])
        self.assertEqual(Evaluator().run(compiled, {'input': values}),
                         {k: arm[k] for k in ('calls', 'decision')})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'structure.html'
            self.assertEqual(report(self.data, path)['kind'], 'report')
            html = path.read_text(encoding='utf-8')
            for term in ('学到的网络', '五组对照', '独立复测', '4 → 6', 'XY + X', '0.25',
                         'data-sort', 'data-tab', 'ui-network-node', 'connect-src'):
                self.assertIn(term, html)
            with self.assertRaises(FileExistsError):
                report(self.data, path)
            self.assertEqual(path.read_text(encoding='utf-8'), html)
