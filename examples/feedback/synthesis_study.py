"""Compare program synthesis with no calibration, a matching one, and one from a different device."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle

HERE = Path(__file__).resolve().parent
SOURCE = '''
import "std/induction" as I;
map(fn(b) { I.synthesize(input.train,input.library,budget=b) },range(1,input.budget+1))
'''
FORECAST = '''
import "std/induction" as I;
let f = I.compile(input.steps);
{predicted:map(f,input.points),source:program_info(I.program(input.steps)).files["main.chaos"]}
'''
TRAIN = (-2, 0, 1, 2, 6)
AUDIT = (-10, -4, -1, 3, 4, 7, 12)
BUDGET = 4
ARMS = ('empty', 'aligned', 'shifted')


def experiment(program, forecast, sensor, libraries, train=TRAIN):
    # The generator sees no family name, test inputs or test outputs.
    rows = [dict(input=x, expect=sensor(x)) for x in train]
    arms = {}
    for name, library in libraries.items():
        brief = dict(train=rows, library=library, budget=BUDGET)
        runs = Evaluator().run(program, {'input': brief})
        result = runs[-1]
        # Each limit is run independently. Only reuse predictions when all
        # smaller searches followed the same prefix and chose the same program.
        for limit, run in enumerate(runs, start=1):
            trace = result['trace'][:limit]
            winner = result['steps'] if limit >= result['tried'] else None
            if (run['trace'] != trace or run['tried'] != len(trace) or run['steps'] != winner
                    or (run['status'] == 'matched') != (winner is not None)):
                raise ValueError('Search changed its earlier choices under a different budget')
        arms[name] = dict(result, library=library, predicted=None,
                          outcomes=[run['status'] for run in runs])

    # Freeze each search result before running a new evaluator on unseen inputs.
    if set(train) & set(AUDIT):
        raise ValueError('Training and audit inputs must be disjoint')
    for arm in arms.values():
        if arm['status'] == 'matched':
            query = dict(steps=arm['steps'], points=list(AUDIT))
            arm.update(Evaluator().run(forecast, {'input': query}))
    expected = list(map(sensor, AUDIT))
    for arm in arms.values():
        arm['exact'] = arm['predicted'] == expected
    return dict(train=rows, expected=expected, **arms)


def scores(trials, name):
    runs = [t[name] for t in trials]
    return dict(byBudget=[sum(a['outcomes'][i] == 'matched' and a['exact'] for a in runs)
                          for i in range(BUDGET)],
                matched=sum(a['status'] == 'matched' for a in runs),
                exact=sum(a['exact'] for a in runs), tried=sum(a['tried'] for a in runs),
                wins=sum(a['exact'] and not t['empty']['exact'] for a, t in zip(runs, trials)),
                losses=sum(not a['exact'] and t['empty']['exact'] for a, t in zip(runs, trials)))


def study():
    program, forecast = ProgramBundle(SOURCE), ProgramBundle(FORECAST)
    trials = []
    for m in (2, 3, 4):
        for b in (-1, 1):
            libraries = dict(empty={}, aligned={'calibrate': [['mul', m], ['add', b]]},
                             shifted={'calibrate': [['mul', m], ['add', -b]]})
            for family, sensor in (('绝对值', lambda x: abs(m*x + b)),
                                   ('上限 8', lambda x: min(m*x + b, 8)),
                                   ('绝对值后限幅', lambda x: min(abs(m*x + b), 10))):
                run = experiment(program, forecast, sensor, libraries)
                trials.append(dict(family=family, slope=m, offset=b, **run))

    # Separate controls. A plausible parent can agree with every observed
    # positive input but invert the sign of previously unseen negative inputs.
    sparse = experiment(program, forecast, lambda x: 3*x + 1,
                        dict(empty={}, prior={'magnitude': [['mul', 3], ['add', 1], ['abs']]}),
                        train=(1, 2))
    square = experiment(program, forecast, lambda x: x*x, dict(empty={}))
    return dict(total=len(trials), inputs=list(TRAIN), audit=list(AUDIT), budget=BUDGET,
                scores={name: scores(trials, name) for name in ARMS}, trials=trials,
                sparse=sparse, square=square)


def report(packet, path):
    source = (HERE / 'synthesis-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': packet}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also export an offline HTML report at a new path')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    data = study()
    if args.html:
        report(data, destination)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
