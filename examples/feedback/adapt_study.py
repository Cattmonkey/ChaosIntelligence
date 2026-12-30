"""Compare three drift responses on the same fixed gain and sensor error grid."""
import argparse
import json
from pathlib import Path
from statistics import mean

from chaos import Evaluator


SOURCE = Path(__file__).with_name('adapt-study.chaos').read_text(encoding='utf-8')
GAINS = (-0.375, -0.0625, 0.0625, 0.1875, 0.375, 0.625, 1.125, 1.375, 1.625, 2.125, 2.75)
NOISE = (-0.125, 0, 0.125)


def compare(rows, policy, reference):
    differences = [r[policy]['finalError'] - r[reference]['finalError'] for r in rows]
    return {'better': sum(d < 0 for d in differences), 'tied': differences.count(0),
            'worse': sum(d > 0 for d in differences)}


def summarize(rows):
    # Refusals and unchanged decisions have the same weight as recovery attempts.
    summary = {}
    for policy in ('gated', 'point', 'bounded'):
        outcomes = [r[policy] for r in rows]
        summary[policy] = {
            'meanError': mean(o['finalError'] for o in outcomes),
            'refusals': sum(o['secondAction'] is None for o in outcomes),
            'zeroActions': sum(o['secondAction'] == 0 for o in outcomes),
        }
    return {'runs': len(rows), 'summary': summary, 'comparisons': {
        'pointVsGated': compare(rows, 'point', 'gated'),
        'boundedVsGated': compare(rows, 'bounded', 'gated'),
        'boundedVsPoint': compare(rows, 'bounded', 'point'),
    }}


def sweep():
    rows = []
    for gain in GAINS:
        trials = [{'gain': gain, 'noise': n} for n in NOISE]
        rows.extend(Evaluator(step_limit=90000).run(SOURCE, {'input': trials}))
    groups = {
        'reversed': summarize([r for r in rows if r['gain'] < 0]),
        'slower': summarize([r for r in rows if 0 < r['gain'] < 1]),
        'faster': summarize([r for r in rows if r['gain'] > 1]),
    }
    # Deliberately violate the constant-gain assumption outside the grid.
    change = {'gain': 0.25, 'noise': 0, 'secondGain': -1}
    counterexample = Evaluator().run(SOURCE, {'input': change})
    return {**summarize(rows), 'groups': groups, 'rows': rows, 'counterexample': counterexample}


def report(results, path):
    from chaos import Framework
    from chaos.example_cli import save_html

    template = Path(__file__).with_name('adapt-report.chaos')
    artifact = Framework.evaluate(template.read_text(encoding='utf-8'), {'input': results})
    return save_html(artifact, path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also save an offline report in a new HTML file')
    args = parser.parse_args()
    if args.html:
        from chaos.example_cli import html_destination
        destination = html_destination(args.html)
    results = sweep()
    if args.html:
        report(results, destination)
    print(json.dumps(results, ensure_ascii=False, indent=2, allow_nan=False))
