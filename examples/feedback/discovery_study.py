"""Compare active sensing against every fixed two-step schedule on four input points."""
import argparse
from itertools import permutations
import json
from pathlib import Path
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle

HERE = Path(__file__).resolve().parent
SOURCE = (HERE / 'discovery-study.chaos').read_text(encoding='utf-8')
KNOWN = (1, 2, 3)
POOL = (4, 6, 7, -4)
BUDGET = 2
SCHEDULES = tuple(permutations(POOL, BUDGET))
AUDIT = (-10, -3, -1, 0, 8, 9, 20)


def experiment(program, sensor, pool=POOL, schedules=SCHEDULES):
    calls = []

    def observe(name, x):
        if name != 'study.observe' or type(x) is not int or x not in pool:
            raise ValueError('Only pool readings are available during selection')
        y = sensor(x)
        calls.append((x, y))
        return y

    brief = dict(known=[dict(input=x, expect=sensor(x)) for x in KNOWN], pool=list(pool),
                 schedules=list(map(list, schedules)), budget=BUDGET)
    run = Evaluator(tool_handler=observe).run(program, {'input': brief})
    policies = [run['active'], *run['fixed']]
    recorded = [(h['input'], h['actual']) for arm in policies for h in arm['history']]
    if recorded != calls or any(len(arm['history']) > BUDGET for arm in policies):
        raise ValueError('Observation history differs from the measured calls or exceeds the budget')

    # No measurements, family identifier, or expected values in the audit pass.
    data = dict(candidates=run['candidates'], audit=list(AUDIT))
    forecasts = Evaluator().run(program, {'input': data})
    for arm in policies:
        arm['predicted'] = forecasts[arm['remaining'][0]] if arm['status'] == 'identified' else None
    return dict(expected=list(map(sensor, AUDIT)), active=run['active'], fixed=run['fixed'])


def abstraction():
    # A fresh process for each stage, including the last read-only invocation.
    with TemporaryDirectory() as folder:
        command = [sys.executable, '-B', '-m', 'chaos', 'run', '--example', 'abstract',
                   '--config', ':memory:', '--db', str(Path(folder) / 'sensors.sqlite3')]

        def run(value=None):
            args = [] if value is None else ['--input-json', json.dumps(value)]
            return json.loads(subprocess.check_output([*command, *args], timeout=60))

        found = run()
        if found['status'] != 'found' or found != run('recall'):
            raise ValueError('Recovered structure does not match the verified library')
        transfer = run('extend')
        recalled = run(-8)
        if transfer['status'] != 'stored' or transfer['revision'] != recalled['revision']:
            raise ValueError('The extended function could not be restored')
        return dict(found, transfer=transfer, recalled=recalled)


def study():
    program = ProgramBundle(SOURCE)
    trials = []
    for slope in (2, 3, 4):
        for offset in (-1, 1):
            def line(x):
                return slope * x + offset

            for family, sensor in [('线性', line), ('绝对值', lambda x: abs(line(x))),
                                   ('区间外饱和', lambda x: line(min(5, x)))]:
                trials.append(dict(family=family, slope=slope, offset=offset, **experiment(program, sensor)))

    def scores(arms):
        return dict(identified=sum(a['status'] == 'identified' for a in arms),
                    exact=sum(a['predicted'] == t['expected'] for a, t in zip(arms, trials)),
                    calls=sum(len(a['history']) for a in arms))

    active = scores([t['active'] for t in trials])
    fixed = [dict(points=list(points), **scores([t['fixed'][i] for t in trials]))
             for i, points in enumerate(SCHEDULES)]
    best = min(fixed, key=lambda a: (-a['exact'], a['calls']))
    average = {k: mean(a[k] for a in fixed) for k in active}

    # These three cases are outside the benchmark denominator.
    exceptions = []
    for name, pool, sensor in [('观测范围不足', (4, 6), lambda x: 3*x + 1),
                               ('候选缺失', POOL, lambda x: 3*min(x, 4) + 1),
                               ('唯一但误判', POOL, lambda x: 3*min(x, 7) + 1)]:
        result = experiment(program, sensor, pool, ())
        exceptions.append(dict(name=name, expected=result['expected'], **result['active']))
    return dict(total=len(trials), known=list(KNOWN), pool=list(POOL), budget=BUDGET, audit=list(AUDIT),
                active=active, fixed=fixed, mean=average, best=best, trials=trials, exceptions=exceptions)


def report(packet, path):
    source = (HERE / 'discovery-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': packet}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also export the measured data to a new offline HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    data = dict(study(), abstraction=abstraction())
    if args.html:
        report(data, destination)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
