"""Compare open-loop, replanning and drift-gated control on fixed simulated gains."""
import argparse
import json
from pathlib import Path
from statistics import mean

from chaos import Evaluator


SOURCE = Path(__file__).with_name('world-study.chaos').read_text(encoding='utf-8')
GAINS = (-1, 0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5)


def sweep():
    rows = [Evaluator().run(SOURCE, {'input': gain}) for gain in GAINS]
    summary = {}
    for policy in ('openLoop', 'replan', 'gated'):
        outcomes = [row[policy] for row in rows]
        summary[policy] = {
            'meanError': mean(o['finalError'] for o in outcomes),
            'overshoots': sum(o['overshoot'] for o in outcomes),
            'refusals': sum(o['secondAction'] is None for o in outcomes),
        }
    # Score every refusal at the last observed state, including ties.
    changes = [r['gated']['finalError'] - r['replan']['finalError']
               for r in rows if r['gateStatus'] == 'drift']
    effect = {'better': sum(d < 0 for d in changes), 'tied': changes.count(0),
              'worse': sum(d > 0 for d in changes)}
    return {'runs': len(rows), 'summary': summary, 'refusalEffect': effect, 'rows': rows}


def report(results, path):
    from chaos import Framework
    from chaos.example_cli import save_html

    template = Path(__file__).with_name('world-report.chaos')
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
