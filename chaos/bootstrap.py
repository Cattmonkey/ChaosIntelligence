"""Rebuild the first-order compiler and interpreter with their own Chaos code."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from .executable_image import compile_executable, load_executable
from .language import Evaluator, LanguageError, ResourceLimit, serializable
from .modules import STDLIB, declarations
from .program import parse_program, decode_program
from .source_format import format_source


def _hash(source):
    return sha256(source.encode("utf8")).hexdigest()


def _root(source):
    if len(source) > 100000:
        raise ResourceLimit("Core source exceeds 100000 characters")
    ir = parse_program(source)
    declarations(decode_program(ir))

    # Preserve all semantic fields. Spans and IDs vary with source layout and
    # should not consume the JSON input budget of a rebuilt compiler.
    def strip(x):
        if type(x) is list:
            return [strip(y) for y in x]
        if type(x) is dict:
            return {k: strip(v) for k, v in x.items() if k not in ("span", "id")}
        return x

    return strip(ir["root"])


def _call(compiler, expression, **data):
    # Only the trusted compiler is linked. The program being translated is data.
    # Force each stage through the existing source-free loader with no effects.
    image = compile_executable('import "core.chaos" as C; ' + expression,
                               files={"core.chaos": compiler})
    vm = Evaluator(step_limit=1200000, timeout=90, optimize_literals=False)
    return vm.run(load_executable(image), data)


def _rewrite(compiler, root):
    text = _call(compiler, "C.rewrite(input)", input=root)
    if type(text) is not str:
        raise LanguageError("Bootstrap compiler did not emit source")
    _root(text)
    return format_source(text)


def _consistent(results):
    # Type-sensitive. Keep record order, which is observable through keys().
    if len({json.dumps(x, ensure_ascii=False, allow_nan=False) for x in results}) != 1:
        raise LanguageError("Core interpreter and generated programs disagree")
    return results[0]


def _entry(code, export, value):
    if export is None:
        if "exports" in code:
            raise LanguageError("A library needs --export NAME and --input-json '[...]'")
        return code, ""
    if export not in code.get("exports", ()) or export not in code["functions"]:
        raise LanguageError("Expected the name of an exported core function")
    if type(value) is not list or len(value) != len(code["functions"][export][0]):
        raise LanguageError("Provide one JSON array with the arguments of the exported function")
    # The name comes from declarations checked by the parser. Never splice input data.
    args = [["at", ["load", "input"], ["const", i]] for i in range(len(value))]
    call = "(" + export + ")(" + ", ".join(f"input[{i}]" for i in range(len(value))) + ")"
    return dict(code, entry=["call", export, args]), "\n" + call


def _exercise(compiler, source, value, export=None):
    root = _root(source)
    code, generated = _call(compiler, "[C.compile(input), C.rewrite(input)]", input=root)
    generated = format_source(generated)
    if _rewrite(compiler, _root(generated)) != generated:
        raise LanguageError("Program rewrite did not reach a fixed point")
    code, suffix = _entry(code, export, value)
    interpreted = _call(compiler, "C.run(code, input)", code=code, input=value)
    plain = Evaluator(step_limit=1200000, timeout=90, optimize_literals=False)
    direct = plain.run(source + suffix, {"input": value})
    executable = load_executable(compile_executable(generated + suffix))
    rebuilt = Evaluator(step_limit=1200000, timeout=90).run(executable, {"input": value})
    result = _consistent([direct, interpreted, rebuilt])
    return generated, {"source": _hash(source), "generated": _hash(generated),
                       "functions": len(code["functions"]), "export": export, "result": result}


# A small independent probe runs after every rebuild. Both branch outcomes,
# simultaneous argument updates and an unforced failure are observable.
_PROBE = """
fn transfer(a, b) {
  if a == 0 { b } else { transfer(a - 1, b + 1) }
}
let x = transfer(input, 5 * 1);
[x, false && (throw "unreachable"), floordiv(x, 2), x % 2]
"""


def bootstrap(source=None, *, value=None, export=None, progress=None):
    """Return (verified Chaos source, evidence) without modifying the installation."""
    serializable(value)
    seed = STDLIB["std/bootstrap"]
    target = _root(source) if source is not None else None
    if target is not None:
        # Reject unsupported user programs before spending a full build budget.
        _entry(_call(seed, "C.compile(input)", input=target), export, value)
    elif export is not None:
        raise LanguageError("An export needs a library file")
    root = _root(seed)
    stages = []
    compiler = seed
    for i, label in enumerate(("seed", "rebuild", "self")):
        if progress:
            progress(label)
        generated = _rewrite(compiler, root if i < 2 else _root(compiler))
        if i and compiler != generated:
            raise LanguageError("Bootstrap fixed point mismatch at " + label)
        stages.append(_hash(generated))
        compiler = generated
    if progress:
        progress("check")
    _, check = _exercise(compiler, _PROBE, 37)
    _consistent([check["result"], [42, False, 21, 0]])
    report = {"seed": _hash(seed), "stages": stages, "fixedPoint": True, "probe": check["result"]}
    if source is not None:
        compiler, report["program"] = _exercise(compiler, source, value, export)
    return compiler, report


def main(argv, *, project_root=None, project_mode=False):
    prog = "chaos project bootstrap" if project_mode else "chaos bootstrap"
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    if project_mode:
        parser.add_argument("--directory", help="Local project directory")
    parser.add_argument("file", nargs="?", help="also compile and check one pure core program, or - for stdin")
    parser.add_argument("--input-json", help="one JSON test input for the program")
    parser.add_argument("--export", help="check a library export with a JSON array of arguments")
    parser.add_argument("--output", type=Path, help="write verified program or compiler to a NEW .chaos file")
    args = parser.parse_args(argv)
    if args.input_json is not None and args.file is None:
        parser.error("--input-json requires a program")
    if args.output is not None and args.output.suffix != ".chaos":
        parser.error("--output must name a new .chaos file")
    try:
        if project_mode:
            from .project import select_project
            project = select_project(args.directory, project_root)

            def program_path(path):
                path = Path(path)
                if path.suffix != ".chaos" or any(part in (".chaos", ".git") for part in path.parts):
                    raise ValueError("Expected a project .chaos source file")
                return project.path(path.as_posix())

            if args.file and args.file != "-":
                args.file = program_path(args.file)
            if args.output is not None:
                args.output = program_path(args.output)
        if args.output is not None and args.output.exists():
            raise ValueError("Output already exists")
        source = None
        if args.file == "-":
            source = sys.stdin.read(100001)
        elif args.file:
            with Path(args.file).open(encoding="utf8") as stream:
                source = stream.read(100001)
        value = json.loads(args.input_json) if args.input_json is not None else None

        def status(stage):
            if sys.stderr.isatty():
                print("chaos bootstrap  " + stage, file=sys.stderr, flush=True)

        text, report = bootstrap(source, value=value, export=args.export, progress=status)
        if args.output is not None:
            with args.output.open("xb") as stream:
                stream.write(text.encode("utf8"))
            report["output"] = str(args.output)
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
        return 0
    except (LanguageError, ValueError, OSError, RecursionError) as exc:
        detail = exc.record() if isinstance(exc, LanguageError) else str(exc)
        print(json.dumps({"error": detail}, ensure_ascii=False), file=sys.stderr)
        return 1
