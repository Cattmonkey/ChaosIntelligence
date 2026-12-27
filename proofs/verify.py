"""Rebuild both proofs and their Chaos examples in a clean temporary directory."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def verify(emit=None, *, emit_core=None):
    program = os.environ.get("CHAOS_LEAN") or "lean"
    executable = shutil.which(program)
    if not executable:
        raise RuntimeError("Lean 4 not found. Install the version in proofs/lean-toolchain "
                           "or point CHAOS_LEAN at its executable.")
    executable = str(Path(executable).absolute())
    with tempfile.TemporaryDirectory(prefix="chaos-proof-") as output:
        # Never import stale checkout artifacts, or write compiler files to the checkout.
        env = dict(os.environ, LEAN_PATH=output)

        def lean(*args):
            run = subprocess.run(
                [executable, "-DwarningAsError=true", *args],
                cwd=HERE, env=env, encoding="utf8", capture_output=True, timeout=120,
            )
            if run.returncode:
                raise RuntimeError(run.stdout + run.stderr or f"Lean exited with {run.returncode}")
            return run.stdout

        for module in ("ChaosCore", "ChaosTape"):
            log = lean("-o", str(Path(output) / (module + ".olean")), module + ".lean")
            print(log, file=sys.stderr, end="")
        # Examples.lean checks the transitive dependencies in Lean itself,
        # independently of diagnostics and terminal output formatting.
        # JSON numbers and booleans must stay distinct even though True == 1 in Python.
        suites = json.loads(lean("--run", "Examples.lean"))
        saved = json.loads((HERE / "vectors.json").read_text(encoding="utf8"))
        if json.dumps(suites, sort_keys=True) != json.dumps(saved, sort_keys=True):
            raise RuntimeError("Lean output differs from proofs/vectors.json. Review the changes.")
        count = sum(len(s["cases"]) for s in suites.values())
        print(f"Checked both proofs and reproduced {count} cases.", file=sys.stderr)
        if emit_core:
            return suites[emit_core]["coreSource"]
        if emit:
            return lean("--run", "Examples.lean", emit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--emit", choices=["increment", "transfer"],
                        help="write a complete Chaos example to standard output after verification")
    output.add_argument("--emit-core", choices=["increment", "transfer", "reverse", "loop"],
                        help="write a std/bootstrap program accepting input.pc, a, b and fuel")
    args = parser.parse_args()
    try:
        source = verify(args.emit, emit_core=args.emit_core)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"Verification failed. {error}\n")
    if source:
        print(source, end="")


if __name__ == "__main__":
    main()
