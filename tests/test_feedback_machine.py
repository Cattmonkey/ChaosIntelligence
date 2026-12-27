"""The feedback driver and the direct interpreter must agree on finite prefixes."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chaos import Evaluator, LanguageError
from chaos.executable_image import compile_executable, load_executable
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
ENTRY = 'feedback-machine.chaos'
FILES = {name: (ROOT / 'examples' / name).read_text(encoding='utf-8')
         for name in (ENTRY, 'counter-machine.chaos')}
CLIENT = '''
    import "feedback-machine.chaos" as F;
    import "counter-machine.chaos" as M;
    let start = input.initial;
    let prefix = await F.run(input.program, start, input.first);
    let resumed = await F.run(input.program, prefix, input.second);
    let direct = M.run(input.program, start.a, start.b, start.pc, input.first + input.second);
    {prefix: prefix, resumed: resumed, direct: direct}
'''


class FeedbackMachine(unittest.TestCase):
    def test_cli_and_executable_demo(self):
        self.assertEqual(analyze(FILES[ENTRY], file=ENTRY, files=FILES, entry=ENTRY)['diagnostics'], [])
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'chaos', 'run', 'examples/' + ENTRY, '--config', ':memory:'],
            cwd=ROOT, text=True, capture_output=True, timeout=30, check=True,
        )
        demo = json.loads(result.stdout)
        image = compile_executable(FILES[ENTRY], files=FILES, entry=ENTRY)
        self.assertEqual(Evaluator().run(load_executable(image)), demo)
        self.assertEqual(demo['direct'], dict(status='halted', pc=2, a=0, b=42, steps=5))
        self.assertEqual(demo['resumed'], demo['direct'])
        self.assertEqual(demo['prefix'], dict(status='fuel_exhausted', pc=1, a=0, b=41, steps=3))
        self.assertEqual(demo['bounded'], dict(status='fuel_exhausted', pc=0, a=5, b=40, steps=3))

    def test_replace_table_resume_from_nonzero_label_and_stop_without_spending_fuel(self):
        # Decrement b, increment a, then halt. Label 0 is deliberately not the entry.
        program = [{'op': 'halt'}, {'op': 'decjz', 'register': 'b', 'zero': 0, 'nonzero': 2},
                   {'op': 'inc', 'register': 'a', 'next': 0}]
        initial = dict(a=41, b=1, pc=1, steps=6)
        for first, second in [(0, 0), (0, 2), (1, 1), (2, 5), (5, 0)]:
            with self.subTest(first=first, second=second):
                payload = dict(program=program, initial=initial, first=first, second=second)
                result = Evaluator().run(CLIENT, {'input': payload}, files=FILES)
                direct = result['direct']
                self.assertEqual(result['resumed'], dict(direct, steps=direct['steps'] + 6))
                self.assertEqual(result['prefix']['steps'], 6 + min(first, 2))
                self.assertEqual(result['prefix']['status'], 'halted' if first >= 2 else 'fuel_exhausted')

    def test_halt_is_free_even_at_zero_fuel_and_invalid_unreachable_rows_are_checked(self):
        source = '''import "feedback-machine.chaos" as F;
            await F.run(input, {pc:0, a:3, b:1, steps:4}, 0)'''
        halt = {'op': 'halt'}
        self.assertEqual(Evaluator().run(source, {'input': [halt]}, files=FILES),
                         dict(status='halted', pc=0, a=3, b=1, steps=4))
        with self.assertRaises(LanguageError) as error:
            Evaluator().run(source, {'input': [halt, {'op': 'unknown'}]}, files=FILES)
        self.assertEqual(error.exception.value, dict(kind='counter_machine', reason='invalid_opcode', pc=1))
