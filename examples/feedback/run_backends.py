"""Local host for the optional feedback examples. No accounts, network or hardware."""
import argparse
import json
from pathlib import Path

from chaos import Framework, Registry, Settings
from chaos.compute_backends import qiskit_tool, signal_tool


HERE = Path(__file__).resolve().parent


def source(filename):
    return (HERE / filename).read_text(encoding='utf-8')


def recording(first, second, length):
    """Independent digital test fixture with a sample and two causal features."""
    previous, current = 0, first
    for index in range(length):
        yield (current, current, 0.25 * current + 0.75 * previous)
        previous, current = current, second if index == 0 else 1.2 * current - previous


def run_readout():
    rows = (*recording(1, 0, 12), *recording(0.25, -0.5, 8))
    registry = Registry()
    spec = signal_tool(lambda index, context: rows[index], count=len(rows), width=3)
    registry.register_tool(spec)
    with Framework(':memory:', registry=registry, settings=Settings(':memory:')) as app:
        app.create_project('recorded', source=source('recorded-readout.chaos'),
                           files={'readout.chaos': source('readout.chaos')},
                           capabilities=[spec.name])
        return app.start('recorded', 1, None, mode='source').result()


def run_aer():
    from qiskit_aer import AerSimulator

    # Only this offline demo trusts the local example to generate its own catalog.
    with Framework(':memory:', settings=Settings(':memory:')) as app:
        app.create_project('ideal', source=source('bell.chaos'), capabilities=[])
        references = {f'bell-{bit}': app.start('ideal', 1, bit, mode='source').result()
                      for bit in (1, 0)}
    shots = 1024
    registry = Registry()
    spec = qiskit_tool(AerSimulator(seed_simulator=42), max_shots=shots * len(references),
                       circuits={key: r['openqasm'] for key, r in references.items()})
    registry.register_tool(spec)
    with Framework(':memory:', registry=registry, settings=Settings(':memory:')) as app:
        app.create_project('sample', source=source('sample-bell.chaos'), capabilities=[spec.name])
        return {key: app.start('sample', 1, {'circuit': key, 'shots': shots,
                                              'correctedZero': r['correctedZero']},
                               mode='source').result() for key, r in references.items()}


def _rotation(eighths):
    return (f'OPENQASM 3.0; include "stdgates.inc"; qubit[1] q; bit[1] c; '
            f'ry({eighths} * pi / 8) q[0]; c[0] = measure q[0];')


def _hybrid_phase(spec, request):
    # A fresh registry per phase means training cannot request the holdout circuits.
    registry = Registry()
    registry.register_tool(spec)
    with Framework(':memory:', registry=registry, settings=Settings(':memory:')) as app:
        app.create_project('hybrid', source=source('hybrid.chaos'), capabilities=[spec.name])
        return app.start('hybrid', 1, request, mode='source').result()


def run_hybrid():
    from qiskit_aer import AerSimulator

    # Use opaque names. Targets are normalized rotation angles on [0, pi].
    train = {'a': 1, 'b': 7, 'c': 3, 'd': 5, 'e': 4}
    holdout = {'f': 2, 'g': 6}
    shots = 4096

    def sampler(catalog, seed):
        return qiskit_tool(AerSimulator(seed_simulator=seed),
                           circuits={k: _rotation(t) for k, t in catalog.items()},
                           max_shots=shots * len(catalog))

    labels = [{'key': k, 'target': t / 8} for k, t in train.items()]
    fit = _hybrid_phase(sampler(train, 2718), {'phase': 'fit', 'labels': labels, 'shots': shots})
    predictions = _hybrid_phase(sampler(holdout, 31415),
                                {'phase': 'predict', 'model': fit['model'],
                                 'circuits': list(holdout), 'shots': shots})
    # Attach independent labels only after both predictions have returned.
    checked = [dict(row, target=holdout[row['receipt']['circuit']] / 8) for row in predictions]
    metrics = {name: sum((r[name] - r['target']) ** 2 for r in checked) / len(checked)
               for name in ('before', 'after')}
    return {**fit, 'holdout': checked, 'holdoutMse': metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aer', action='store_true', help='also sample both circuits on local Aer')
    parser.add_argument('--hybrid', action='store_true', help='learn a classical readout from Aer counts')
    args = parser.parse_args()
    output = {'synthetic': run_readout()}
    try:
        if args.aer:
            output['aer'] = run_aer()
        if args.hybrid:
            output['hybrid'] = run_hybrid()
    except ImportError:
        parser.error('--aer and --hybrid require qiskit, qiskit-qasm3-import and qiskit-aer')
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
