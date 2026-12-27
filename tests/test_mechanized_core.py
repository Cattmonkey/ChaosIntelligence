"""Exercise Lean-emitted Chaos in the real evaluator, including without Lean."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from chaos import Evaluator, Framework
from chaos.bootstrap import _root
from chaos.executable_image import compile_executable, load_executable
from chaos.program import format_program, parse_program


ROOT = Path(__file__).resolve().parents[1]
PROOFS = ROOT / "proofs"
VECTORS = json.loads((PROOFS / "vectors.json").read_text(encoding="utf8"))
FILES = {"counter-machine.chaos": (ROOT / "examples/counter-machine.chaos").read_text(encoding="utf8")}
CALL = "compiled(input.pc, input.a, input.b, input.fuel)"


class MechanizedCore(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("CHAOS_LEAN") or shutil.which("lean"),
                         "Lean not found. Run proofs/verify.py for strict verification.")
    def test_rebuild_proofs_and_reproduce_examples(self):
        result = subprocess.run(
            [sys.executable, "-B", str(PROOFS / "verify.py"), "--emit", "increment"],
            cwd=ROOT, capture_output=True, encoding="utf8", timeout=500,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Framework.evaluate(result.stdout),
                         dict(status="halted", steps=8, pc=2, a=0, b=41))

    def function(self, source):
        ev = Evaluator(step_limit=1000000, timeout=30)
        self.addCleanup(ev.suspension.finish)
        fn = ev.run(source, files=FILES)
        return lambda *args: ev.invoke(fn, list(args))

    def test_source_and_independent_counter_interpreter(self):
        machine = self.function('import "counter-machine.chaos" as M; M.run')
        self.assertEqual(set(VECTORS), {"transfer", "reverse", "loop", "increment"})
        for name, suite in VECTORS.items():
            execute = self.function(suite["source"] + "; compiled")
            for case in suite["cases"]:
                s, expected = case["input"], case["expected"]
                with self.subTest(name=name, state=s):
                    self.assertEqual(execute(s["pc"], s["a"], s["b"], s["fuel"]), expected)
                    if name != "increment":
                        self.assertEqual(machine(suite["table"], s["a"], s["b"], s["pc"], s["fuel"]),
                                         expected)

    def test_ir_and_executable(self):
        for name, suite in VECTORS.items():
            program = suite["source"] + "; " + CALL
            ir = format_program(parse_program(program))
            image = load_executable(compile_executable(program))
            for case in suite["cases"]:
                with self.subTest(name=name, state=case["input"]):
                    bindings = {"input": case["input"]}
                    self.assertEqual(Framework.evaluate(ir, bindings), case["expected"])
                    self.assertEqual(Framework.evaluate(image, bindings), case["expected"])

    def test_bootstrap_compiler_and_interpreter(self):
        # Compile once per machine and reuse its images for every input, including
        # the 98-transition carry. Each suite has its own bounded evaluator.
        for name, suite in VECTORS.items():
            ev = Evaluator(step_limit=1200000, timeout=180, optimize_literals=False)
            self.addCleanup(ev.suspension.finish)
            lower, rewrite, execute = ev.run(
                'import "std/bootstrap" as B; [B.compile, B.rewrite, B.run]'
            )
            source = suite["coreSource"]
            root = _root(source)
            code = ev.invoke(lower, [root])
            generated = ev.invoke(rewrite, [root])
            self.assertNotEqual(generated, source)
            rebuilt = load_executable(compile_executable(generated))
            for case in suite["cases"]:
                value, expected = case["input"], case["expected"]
                with self.subTest(name=name, state=value):
                    interpreted = ev.invoke(execute, [code, value])
                    rewritten = Framework.evaluate(rebuilt, {"input": value})
                    self.assertEqual(interpreted, expected)
                    self.assertEqual(rewritten, expected)

    def test_replay_from_each_tape_boundary(self):
        execute = self.function(VECTORS["increment"]["source"] + "; compiled")
        for boundary in range(10):
            with self.subTest(boundary=boundary):
                first = execute(0, 0, 26, boundary)
                last = execute(first["pc"], first["a"], first["b"], 9 - boundary)
                self.assertEqual(last, dict(pc=2, a=0, b=41, steps=8 - first["steps"],
                                            status="halted"))

    def test_binary_increment_matches_arithmetic_on_all_small_inputs(self):
        execute = self.function(VECTORS["increment"]["source"] + "; compiled")
        for number in range(32):
            bits = bin(number)[2:]
            encoded = sum((int(bit) + 1) * 3 ** i for i, bit in enumerate(bits))
            with self.subTest(number=number):
                out = execute(0, 0, encoded, 2 * len(bits) + 2)
                self.assertEqual((out["status"], out["pc"]), ("halted", 2))

                # Read out the head-relative tape, with symbol 1 for 0 and 2 for 1.
                def digits(value):
                    result = ""
                    while value:
                        value, digit = divmod(value, 3)
                        self.assertIn(digit, (1, 2))
                        result += str(digit - 1)
                    return result

                self.assertEqual(digits(out["a"])[::-1] + digits(out["b"]), bin(number + 1)[2:])
