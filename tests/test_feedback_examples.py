"""Executable examples exercise the actual language and an isolated CLI host."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from chaos import Evaluator, LanguageError
from chaos.executable_image import compile_executable, load_executable
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples' / 'feedback'


def run_cli(name, *args):
    result = subprocess.run(
        [sys.executable, '-B', '-m', 'chaos', 'run', str(EXAMPLES / name), '--config', ':memory:', *args],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class FeedbackExamples(unittest.TestCase):
    def test_bell_measurement_control_and_phase_interference(self):
        expected = run_cli('bell.chaos')
        branches = expected['branches']
        self.assertEqual([b['bit'] for b in branches], [0, 1])
        for branch in branches:
            self.assertAlmostEqual(branch['probability'], 0.5)
            self.assertAlmostEqual(branch['beforeOne'], branch['bit'])
            self.assertAlmostEqual(branch['afterZero'], 1)
        self.assertAlmostEqual(expected['correctedZero'], 1)
        # |1 + exp(i theta)|^2/4 for theta = 0, pi/2, pi.
        self.assertEqual(len(expected['interference']), 3)
        for observed, analytic in zip(expected['interference'], (1, 0.5, 0)):
            self.assertAlmostEqual(observed, analytic)

        seen = []

        def relay(name, config, observation):
            self.assertEqual(name, 'relay')
            self.assertEqual(config['tools'], [])
            self.assertIs(type(observation), int)
            seen.append(observation)
            return {'result': observation}

        source = (EXAMPLES / 'bell.chaos').read_text(encoding='utf-8')
        self.assertEqual(analyze(source)['diagnostics'], [])
        image = compile_executable(source)
        actual = Evaluator(agent_handler=relay).run(load_executable(image), {'input': None})
        self.assertEqual(actual, expected)
        self.assertEqual(seen, [0, 1])
        self.assertEqual(actual['openqasm'].splitlines(), [
            'OPENQASM 3.0;', 'include "stdgates.inc";', 'qubit[2] q;', 'bit[2] c;',
            'h q[0];', 'cx q[0], q[1];', 'c[0] = measure q[0];',
            'if (c[0]) { x q[1]; }', 'c[1] = measure q[1];',
        ])

    def test_reversed_trigger_changes_simulation_and_openqasm_together(self):
        result = run_cli('bell.chaos', '--input-json', '0')
        self.assertEqual([b['afterZero'] for b in result['branches']], [0, 0])
        self.assertEqual(result['correctedZero'], 0)
        self.assertEqual(result['openqasm'].splitlines()[-2:], [
            'if (!c[0]) { x q[1]; }', 'c[1] = measure q[1];',
        ])

    def test_unsupported_control_or_gate_order_fails_before_calling_relay(self):
        source = (EXAMPLES / 'bell.chaos').read_text(encoding='utf-8')
        reordered = source.replace('Measure0(), X1If(trigger)', 'X1If(trigger), Measure0()')
        unsupported = source.replace('fn(bit) { bit == trigger }', 'fn(bit) { true }')
        self.assertNotEqual(reordered, source)
        self.assertNotEqual(unsupported, source)
        cases = [(source, bit) for bit in (True, 1.0, 2, -1, '1', [1])]
        cases.extend([(reordered, 1), (unsupported, 1)])
        for program, trigger in cases:
            with self.subTest(trigger=trigger), self.assertRaises(LanguageError) as rejected:
                ev = Evaluator(agent_handler=lambda *args: self.fail('invalid circuit called relay'))
                ev.run(program, {'input': trigger})
            self.assertEqual(rejected.exception.code, 'user_throw')
            self.assertIn('X1If', rejected.exception.value)

    def test_bell_rejects_an_incorrect_relay(self):
        source = (EXAMPLES / 'bell.chaos').read_text(encoding='utf-8')
        for replacement in (lambda bit: 1 - bit, lambda bit: bool(bit)):
            with self.assertRaises(LanguageError) as rejected:
                ev = Evaluator(agent_handler=lambda name, config, bit: {'result': replacement(bit)})
                ev.run(source, {'input': None})
            self.assertEqual(rejected.exception.code, 'user_throw')
            self.assertEqual(rejected.exception.value, 'Unexpected bit')

    def test_reservoir_contracts_after_one_input_difference(self):
        source = (EXAMPLES / 'reservoir.chaos').read_text(encoding='utf-8')
        self.assertEqual(analyze(source)['diagnostics'], [])
        rows = run_cli('reservoir.chaos')
        self.assertEqual(Evaluator().run(load_executable(compile_executable(source))), rows)
        self.assertEqual([r['sample'] for r in rows], [1, 0, 0, 0.4, -0.3, 0, 0, 0])
        # The first two trial states are (1/2, 1/3) and (1/4, 1/25).
        self.assertAlmostEqual(rows[0]['readout'], 1/3)
        self.assertAlmostEqual(rows[1]['readout'], 0.192)
        self.assertAlmostEqual(rows[0]['memory'], 0.5)
        self.assertAlmostEqual(rows[1]['memory'], 0.25)
        for previous, current in zip(rows, rows[1:]):
            self.assertGreater(current['memory'], 0)
            self.assertLessEqual(current['memory'], 0.75 * previous['memory'] + 1e-14)


if __name__ == '__main__':
    unittest.main()
