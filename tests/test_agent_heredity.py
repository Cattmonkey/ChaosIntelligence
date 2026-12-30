"""Replay recorded-plan review with no network access, including the model branch."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, Settings, compile_executable, load_executable
from chaos.evaluation import evaluate
from chaos.harness import NativeHarness
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'examples/feedback/agent-heredity.chaos'
SOURCE = DEMO.read_text(encoding='utf-8')
DESIGNER = {'kind': 'agent', 'name': 'designer', 'config': {
    'provider': 'model', 'role': 'planner', 'route': 'learning-heredity',
    'prompt': '为方案评审提出一组新权重，依次表示目标匹配、证据质量、延迟惩罚。三项指标范围均为 0 到 10。偏重证据，同时避免高延迟与偏题。仅返回含三个数字的 JSON 数组，每项介于对应的 lower 和 upper 之间。',
    'tools': [], 'maxSteps': 1}}
BRIEF = {'parent': [3, 0, 0], 'mate': [1, 3, 0], 'child': [3, 3, 1],
         'lower': [0, 0, 0], 'upper': [4, 4, 4], 'generation': 1}


class AgentHeredity(unittest.TestCase):
    def setUp(self):
        for cls, name in [(Settings, 'resolve'), (NativeHarness, '_client')]:
            guard = patch.object(cls, name, side_effect=AssertionError('Live provider used'))
            guard.start()
            self.addCleanup(guard.stop)

    def model(self, reply):
        # The fixture matches the *entire* Agent input. An accidental leak of
        # validation tasks, answer labels or audit cases invalidates the test.
        row = {'definition': DESIGNER, 'input': BRIEF, 'actions': [{'final': reply}]}
        report = evaluate(SOURCE, {'useModel': True}, fixtures={'agents': [row]})
        self.assertTrue(report['fixtures']['passed'])
        self.assertEqual(report['fixtures']['agents'][0]['completed'], 1)
        return report['value']

    def test_offline_cli_and_compiled_image_are_identical(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        result = evaluate(SOURCE, None, fixtures={})['value']
        self.assertFalse(result['useModel'])
        self.assertEqual(result['tasks'], ['检索', '修复', '调度', '核对'])
        generation = result['generation']
        self.assertEqual([r['scores'] for r in generation['trials']],
                         [[4, 8, 5, 4], [9, 3, 5, 2], [9, 8, 9, 4]])
        self.assertEqual(generation['winner'], 'child')
        self.assertEqual(generation['state']['genes'], [3, 3, 1])
        self.assertIsNone(generation['lineage']['proposal'])
        self.assertEqual(result['audit'], {'task': '报告', 'before': 2, 'after': 8})
        self.assertEqual(evaluate(SOURCE, {'useModel': False}, fixtures={})['value'], result)
        ev = Evaluator()
        self.assertEqual(ev.run(load_executable(compile_executable(SOURCE)), {'input': None}), result)
        self.assertLess(ev.steps, 30000)
        cli = subprocess.run([sys.executable, '-B', '-m', 'chaos', 'run', str(DEMO),
                              '--config', ':memory:'], cwd=ROOT, timeout=30, check=True,
                             text=True, capture_output=True)
        self.assertEqual(json.loads(cli.stdout), result)

    def test_requires_explicit_boolean_opt_in_before_invoking_agent(self):
        for value in (True, 'model', {}, {'useModel': 1}, {'useModel': 'true'},
                      {'useModel': True, 'extra': False}):
            with self.subTest(value=value), self.assertRaises(LanguageError):
                Evaluator(agent_handler=lambda *args: self.fail('Unexpected model call')).run(
                    SOURCE, {'input': value})

    def test_model_can_win_lose_or_tie_on_the_same_tasks(self):
        for text, expected in [('[2,3,2]', 'proposal'), ('[0,0,0]', 'child'), ('[3,3,1.1]', 'parent')]:
            with self.subTest(text=text):
                result = self.model(text)
                self.assertTrue(result['useModel'])
                g = result['generation']
                self.assertEqual(g['winner'], expected)
                self.assertEqual(g['accepted'], expected != 'parent')
                self.assertEqual(g['lineage']['proposal'], json.loads(text))
                if expected == 'proposal':
                    self.assertEqual(g['trials'][-1]['scores'], [9, 8, 9, 9])
                self.assertEqual(result['audit']['after'], 2 if expected == 'parent' else 8)

    def test_closed_output_contract_never_executes_model_text(self):
        for reply in ('fn f() { 1 }', 'Prefix [2,3,2]', '[[1],2,3]', '[5,1,0]', '[0,0]',
                      '[true,0,1]', ' ' * 128 + '[2,3,2]', {'weights': [2, 3, 2]}):
            with self.subTest(reply=reply), self.assertRaises(LanguageError):
                self.model(reply)


if __name__ == '__main__':
    unittest.main()
