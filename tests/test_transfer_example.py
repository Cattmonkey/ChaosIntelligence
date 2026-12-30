"""One-shot displacement prediction on independently simulated carts."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chaos import Evaluator, LanguageError, compile_executable, load_executable
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / 'examples/feedback/transfer.chaos').read_text(encoding='utf-8')


def model(weight):
    return [{'weights': [[0, weight]], 'bias': [0], 'activation': 'linear'}]


class TransferExampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = load_executable(compile_executable(SOURCE))

    def run_example(self, gain=None):
        results = []
        for code in (SOURCE, self.image):
            ev = Evaluator(agent_handler=lambda *args: self.fail('Unexpected agent call'))
            results.append(ev.run(code, {'input': gain}))
            self.assertLess(ev.steps, 30000)
        self.assertEqual(results[0], results[1])
        return results[0]

    def test_admits_initialization_then_calibrates_a_separate_cart(self):
        self.assertEqual(analyze(SOURCE)['diagnostics'], [])
        # A and B learn weights 0.5 and 1.5 independently. After a +1
        # sample from gain g, a prior w predicts (3*g+w)/2 at +2.
        self.assertEqual(self.run_example(), dict(
            tasks=[dict(name='A', steps=2), dict(name='B', steps=2)],
            gains=[0.75, 1.25], before=[-0.375, -0.625], after=[-0.125, -0.125],
            improved=[0, 1], regressed=[], accepted=True,
            candidate=model(1), selected=model(1),
            audit=dict(initial=2, adapted=2.1875, observed=2.25)))

    def test_one_regression_vetoes_a_better_mean_including_cli(self):
        result = self.run_example(0.25)
        self.assertEqual(result['gains'], [0.25, 1.25])
        self.assertEqual(result['before'], [-0.125, -0.625])
        self.assertEqual(result['after'], [-0.375, -0.125])
        self.assertGreater(sum(result['after']), sum(result['before']))
        self.assertEqual(result['improved'], [1])
        self.assertEqual(result['regressed'], [0])
        self.assertFalse(result['accepted'])
        self.assertEqual(result['candidate'], model(1))
        self.assertEqual(result['selected'], model(0))
        self.assertEqual(result['audit'], dict(initial=0, adapted=1.6875, observed=2.25))
        cli = subprocess.run(
            [sys.executable, '-B', '-m', 'chaos', 'run', '--example', 'transfer',
             '--config', ':memory:', '--input-json', '0.25'],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(cli.stdout), result)

    def test_tie_on_one_cart_permits_strict_improvement_on_the_other(self):
        result = self.run_example(0.5)
        self.assertEqual(result['before'], [-0.25, -0.625])
        self.assertEqual(result['after'], [-0.25, -0.125])
        self.assertEqual(result['improved'], [1])
        self.assertEqual(result['regressed'], [])
        self.assertTrue(result['accepted'])

    def test_gain_requires_a_number(self):
        for value in (True, '0.25', {'gain': 0.25}):
            with self.subTest(value=value), self.assertRaises(LanguageError):
                Evaluator().run(SOURCE, {'input': value})


if __name__ == '__main__':
    unittest.main()
