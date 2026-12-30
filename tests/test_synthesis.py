"""Behavioral tests of the bounded Chaos synthesizer and executable path."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from chaos import (Evaluator, Framework, LanguageError, Settings,
                   compile_executable)
from chaos.ide_language import analyze, format_source
from chaos.modules import ProgramBundle
from chaos.runtime import Context


IMPORT = 'import "std/induction" as I; '
SOURCE = IMPORT + 'I.synthesize(input.train,input.library,budget=input.budget)'
DEMO = (Path(__file__).resolve().parents[1] / 'examples/feedback/synthesize.chaos').read_text(encoding='utf-8')
POINTS = (-2, 0, 1, 2, 6)
LINE = [['mul', 3], ['add', 1]]
LIMIT = [['abs'], ['upper', 10]]


def rows(fn, xs=POINTS):
    return [dict(input=x, expect=fn(x)) for x in xs]


def meter(x):
    return min(abs(3*x+1), 10)


class SynthesisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = ProgramBundle(SOURCE)

    def search(self, train, library=None, budget=10):
        data = dict(train=train, library={} if library is None else library, budget=budget)
        return Evaluator().run(self.bundle, {'input': data})

    def test_cold_start_counterexamples_and_ancestry_replay_in_order(self):
        data = rows(meter)
        result = self.search(data)
        self.assertEqual(result, self.search(data[::-1]))
        self.assertEqual(result['steps'], LINE+LIMIT)
        self.assertEqual([n['origin'] for n in result['trace']], ['fit','fit','reflect','cap'])
        self.assertEqual([n['fromIndex'] for n in result['trace']], [None, None, 1, 2])
        self.assertEqual(result['trace'][1]['counterexample'], dict(input=-2, expect=5, actual=-5))
        self.assertEqual(result['trace'][2]['counterexample'], dict(input=6, expect=10, actual=19))
        for budget in (1, 2, 3):
            trial = self.search(data, budget=budget)
            self.assertEqual(trial['status'], 'exhausted')
            self.assertEqual(trial['trace'], result['trace'][:budget])
            self.assertIsNone(trial['steps'])
        self.assertEqual(self.search(data, budget=4), result)
        self.assertEqual(Framework.evaluate(IMPORT + 'I.synthesize(input)', {'input':data}), result)

    def test_structural_dedup_parent_order_and_composition(self):
        data = rows(meter)
        lib = {'calibrate': LINE, 'limit': LIMIT}
        expected = self.search(data, lib, 2)
        self.assertEqual(expected['steps'], LINE+LIMIT)
        self.assertEqual(expected['parents'], ['calibrate', 'limit'])
        self.assertEqual(expected['trace'][1]['origin'], 'compose')
        self.assertEqual(expected, self.search(data, {'z': LINE, 'limit': LIMIT, 'calibrate': LINE}, 2))
        # Different bodies indistinguishable on some samples stay eligible.
        result = self.search(rows(abs), {'a': [['add',0]],'b':[['abs']]})
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(result['tried'], 2)
        self.assertNotEqual(result['trace'][0]['steps'], result['steps'])

    def test_weak_old_function_leaves_room_for_a_fresh_proposal(self):
        train = rows(lambda x: min(3*x+1,8))
        result = self.search(train, {'other':[['mul',3],['add',-1]]}, 3)
        self.assertEqual([e['origin'] for e in result['trace']], ['library','fit','cap'])
        self.assertEqual(result['steps'], LINE+[['upper',8]])
        self.assertEqual(result['parents'], [])
        self.assertEqual(result['trace'][0]['errors'], len(train))

    def test_refit_nonlinear_feature_and_decline_fractional_slope(self):
        result = self.search(rows(lambda x: min(3*abs(x)+1,10)))
        self.assertEqual(result['steps'], [['abs']]+LINE+[['upper',10]])
        self.assertIn('refit', [n['origin'] for n in result['trace']])
        half = self.search(rows(lambda x: x//2, (0,2,4,6)), budget=12)
        self.assertEqual(half['status'], 'unresolved')
        self.assertIsNone(half['steps'])
        self.assertFalse(any(n['origin']=='fit' for n in half['trace']))
        self.assertTrue(all(n['errors'] > 0 for n in half['trace']))
        self.assertEqual(len({json.dumps(n['steps']) for n in half['trace']}), half['tried'])

    def test_all_library_values_validated_before_first_match(self):
        train = rows(lambda x: 3*x+1)
        for malformed in ([['add', True]], [['mul', 2.0]], [['abs']]*7, [], 'x', [['add',1001]],
                          [['eval','unexpected']], [['upper','1); throw 1']]):
            with self.subTest(recipe=malformed), self.assertRaises(LanguageError):
                self.search(train, {'a': LINE, 'z': malformed}, 1)
        for lib in ({' ': LINE}, {'x'*65: LINE}, {str(i): LINE for i in range(9)}):
            with self.assertRaises(LanguageError):
                self.search(train, lib)
        for b in (0, -1, True, 1.0, 13):
            with self.assertRaises(LanguageError):
                self.search(train, {}, b)
        for cases in ([train[0]], train+[train[0]], [dict(input=True, expect=4),train[1]],
                      [dict(input=0, expect=1000000001),train[0]]):
            with self.assertRaises(LanguageError):
                self.search(cases)
        name = 'old / "sensor" + (x)'
        r = self.search(train,{name:LINE})
        self.assertEqual(r['parents'],[name])
        self.assertEqual(r['steps'], LINE)

    def test_full_library_and_twelve_trials_share_default_runtime_budget(self):
        lib = {str(i): [['add',i+2],['abs'],['mul',3],['add',1],['abs'],['upper',i+5]]
               for i in range(8)}
        r = self.search(rows(lambda x:x*x, (-6,-2,-1,0,1,2,3,6)),lib,12)
        self.assertEqual((r['tried'],r['status']), (12,'exhausted'))
        self.assertTrue(all(0 < len(n['steps']) <= 6 for n in r['trace']))
        self.assertEqual([n['steps'] for n in r['trace'][:8]], list(lib.values()))

    def test_ide_and_compiled_demo_automatically_assemble_and_check_new_functions(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        params = analyze(IMPORT+'I.synthesize(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params],['train','library','budget'])
        self.assertTrue(params[1]['optional'])
        self.assertEqual(params[2]['mode'],'keyword_only')
        self.assertTrue(analyze(IMPORT+'I.learn(')['signatureHelp']['parameters'][2]['optional'])
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app, patch.object(
                Context,'model_agent',side_effect=AssertionError('No model expected')):
            app.create_project('p',source=DEMO,capabilities=['memory.read','memory.compare_exchange'])

            def run(value=None):
                return app.start_executable('p',1,image,value).result(45)

            self.assertEqual(run(rows(meter))['steps'], LINE+LIMIT)
            self.assertFalse(app._store.memory_read('p','lab.synthesis.v1')['exists'])
            first = run()
            self.assertEqual((first['status'],first['revision']),('stored',1))
            self.assertEqual(first['tasks'][2]['search']['parents'],['distance','gain'])
            self.assertEqual(first['tasks'][2]['parent'],'distance')
            original = run(-8)
            self.assertEqual((original['meter'],original['limited']),(21,None))
            result = run('limit')
            self.assertEqual((result['status'],result['revision']),('stored',2))
            self.assertEqual(result['tasks'][0]['parent'],'meter')
            latest = run(-8)
            self.assertEqual((latest['meter'],latest['limited'],latest['revision']),(21,9,2))
            self.assertEqual(latest['source'],original['source'])
            refusal = run('reject')
            self.assertEqual((refusal['status'],refusal['revision']),('rejected',2))
            self.assertEqual(refusal['tasks'][0]['attempts'][0]['counterexample'],
                             dict(input=5,expect=8,actual=11))
            self.assertEqual(run(-8), latest)
