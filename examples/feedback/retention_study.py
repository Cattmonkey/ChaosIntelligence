"""Run the same Chaos controller in a serial, deterministic initialization sweep."""
import argparse
import json
from pathlib import Path
from statistics import mean

from chaos import Evaluator


SOURCE = Path(__file__).with_name('retention.chaos').read_text(encoding='utf-8')
SLOPES = tuple(i / 4 for i in range(-4, 5) if i)
METRICS = ('oldError', 'newError', 'meanError', 'newHeavyError')


def sweep(slopes=SLOPES):
    # Each program evaluates six held-out points and a B-only baseline.
    # No module or learned state is shared between initializations.
    rows = [Evaluator(step_limit=70000).run(SOURCE, {'input': {'slope': s}}) for s in slopes]
    averages = {
        branch: {metric: mean(row[branch][metric] for row in rows) for metric in METRICS}
        for branch in ('afterA', 'recentOnly', 'withReplay', 'onlyB')
    }
    replay_wins = {
        metric: sum(row['withReplay'][metric] < row['recentOnly'][metric] for row in rows)
        for metric in METRICS
    }
    return {'runs': len(rows), 'averages': averages, 'replayWins': replay_wins, 'rows': rows}


def report(results, path):
    from chaos import Framework
    from chaos.example_cli import save_html

    template = Path(__file__).with_name('retention-report.chaos')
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
