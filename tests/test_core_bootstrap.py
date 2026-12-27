"""Hot and rebuilt compilers share the actual language front end and VM."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, ResourceLimit
from chaos.bootstrap import _consistent, _exercise, _hash, _root, bootstrap
from chaos.ide_language import analyze
from chaos.modules import STDLIB
from chaos.program import parse_program

ROOT = Path(__file__).resolve().parents[1]
SEED = STDLIB['std/bootstrap']
EXAMPLE = ROOT / 'examples/bootstrap.chaos'


class CoreBootstrap(unittest.TestCase):
    def test_feedback_learns_and_rewrites_an_independent_policy(self):
        driver = EXAMPLE.parent / "learning-core" / "main.chaos"
        command = [sys.executable, "-B", "-m", "chaos", "run", str(driver), "--config", ":memory:"]
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["coefficients"], [3, 1])
        self.assertEqual([r["accepted"] for r in result["history"]], [False, True])
        self.assertEqual((result["active"], result["checked"]), (14, 43))
        # Use the generated library in a fresh project without a model or provider.
        source = 'import "lib.chaos" as P; P.predict(9)'
        self.assertEqual(Evaluator().run(source, files={"lib.chaos": result["source"]}), 28)

    def test_fixed_point_through_cli_and_new_file_only(self):
        source = EXAMPLE.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory, 'increment.chaos')
            command = [sys.executable, '-B', '-m', 'chaos', 'bootstrap', str(EXAMPLE),
                       '--output', str(target)]
            proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=480)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data['fixedPoint'])
            self.assertEqual(data['seed'], _hash(SEED))
            self.assertEqual(len(data['stages']), 3)
            self.assertEqual(len(set(data['stages'])), 1)
            self.assertNotIn(data['seed'], data['stages'])
            self.assertEqual(data['probe'], [42, False, 21, 0])
            self.assertEqual(data['program']['result'], {'pc': 2, 'a': 0, 'b': 41})
            self.assertEqual(EXAMPLE.read_bytes(), source)
            original = target.read_bytes()
            self.assertEqual(_hash(original.decode()), data['program']['generated'])
            self.assertIn('26', original.decode())
            self.assertNotIn('2 * 3', original.decode())
            self.assertEqual(Evaluator().run(original.decode(), {'input': 2})['b'], 5)
            proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('exists', proc.stderr)
            self.assertEqual(target.read_bytes(), original)

    def test_compiled_compiler_executes_inside_the_chaos_interpreter(self):
        # Re-run the generated compiler as data, independent of the source emitter.
        small = _root('fn add(x) { x + 20 * 2 } add(input)')
        ev = Evaluator(step_limit=1200000, timeout=90)
        result = ev.run("""
            import "std/bootstrap" as B;
            let self = B.compile(input);
            let rebuild = set(self, "entry", ["call", "compile", [["load", "input"]]]);
            let nested = B.run(rebuild, small);
            [nested == B.compile(small), B.run(nested, 2)]
        """, {'input': _root(SEED), 'small': small})
        self.assertEqual(result, [True, 42])

    def test_reflection_roundtrip_in_ordinary_program(self):
        program = '''
            import "std/bootstrap" as B;
            let p = program_from({kind:"program",entry:"x.chaos",
                files:{"x.chaos":"fn double(x) { x * 2 } double(input + 2 * 3)"},
                languageVersions:{"x.chaos":2}});
            let root = program_ir(p).root;
            let code = B.compile(root);
            let text = B.rewrite(root);
            let next = program_edit(p, "x.chaos", [{op:"replace_source",source:text}]);
            let edited = program_ir(next).root;
            [B.run(json_copy(code), 15), B.run(B.compile(edited), 15), B.rewrite(edited) == text]
        '''
        self.assertEqual(analyze(program)['diagnostics'], [])
        self.assertEqual(Evaluator().run(program), [42, 42, True])
        self.assertEqual(analyze(SEED)['diagnostics'], [])

    def test_branches_tail_recursion_scopes_and_quoted_keys(self):
        source = r'''
        rec {
            fn even(n){ if n == 0 {true} else { odd(n - 1) }}
            fn odd(n){ if n == 0 {false} else { even(n - 1) }}
        }
        fn twice(x) { let y = x + x; y }
        let key = "引号\"";
        let r = {"引号\"":twice(input.x), b:[true, false]};
        [r[key], even(150), false && (throw 1), true || (throw 2),
          if true {let y = -5; y - 3} else {0}, r.b[1], -input.x]
        '''
        emitted, report = _exercise(SEED, source, {'x': 21})
        self.assertEqual(report['result'], [42, True, False, True, -8, False, -21])
        self.assertNotEqual(parse_program(source)['semanticHash'], parse_program(emitted)['semanticHash'])

    def test_unsupported_programs_fail_closed_before_any_effect(self):
        for source in ['tool("memory.read", "x")', 'unknown(1)', 'var x = 1; x',
                       'fn a(x){b(x)} fn b(x){x} a(0)', 'fn f(x){x} f()',
                       'fn h(x:Int){x} h(1)', 'fn h(input){input} h(1)',
                       'let local = 1; let local = 2; local', '1.2', 'true && 1',
                       'if false { tool("side", 1) } else { 2 }']:
            with self.subTest(source=source), self.assertRaises(LanguageError):
                Evaluator().run('import "std/bootstrap" as B; B.run(B.compile(input), null)',
                                {'input': _root(source)})

    def test_scope_and_contextual_identifiers_survive_reparse(self):
        for program, result in [
            ('fn f(x){let g=x+1;g} fn g(y){y+1} g(f(2))', 4),
            ('fn f(){5} do {let f=f(); f}', 5),
            ('let quote=true; if (quote) {1} else {2}', 1),
            ('fn f(await){if (await){1}else{2}} f(true)', 1),
            ('fn go(n){n==0 || go(n-1)} go(150)', True),
            ('fn go(n){n!=0 && go(n-1)} go(150)', False),
        ]:
            with self.subTest(program=program):
                self.assertEqual(_exercise(SEED, program, None)[1]['result'], result)

    def test_change_failure_and_limits(self):
        with self.assertRaises(LanguageError):
            bootstrap('input', value=float('nan'))
        with patch('chaos.bootstrap._rewrite', side_effect=['1', '2']):
            with self.assertRaisesRegex(LanguageError, 'fixed point'):
                bootstrap()
        with self.assertRaises(LanguageError):
            _consistent([False, 0])
        with self.assertRaises(ResourceLimit):
            _root(' ' * 100001)
        with self.assertRaises(ResourceLimit):
            Evaluator(step_limit=5000).run(
                'import "std/bootstrap" as B; B.run(B.compile(input), null)',
                {'input': _root('fn loop(n){loop(n+1)} loop(0)')})

    def test_library_requires_a_real_call_to_an_export(self):
        source = 'fn hidden(a){a*2} fn add(a,b){a+hidden(b)} export {add};'
        emitted, report = _exercise(SEED, source, [20, 11], "add")
        self.assertEqual(report['result'], 42)
        self.assertIn('export', emitted)
        for name, args in [(None, []), ("add", [0]), ("hidden", [42]), ("add", "bad")]:
            with self.assertRaises(LanguageError):
                bootstrap(source, export=name, value=args)
