"""Compare a feedback-driven Chaos curriculum with all 24 fixed task orders."""
import argparse
from functools import lru_cache
from itertools import permutations
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle
from .consolidation_study import COMPACT, GAINS, HOLDOUT, PROBES, REVIEW, lesson
from .plasticity_study import BUDGET, CAPACITY, CREATE, LEARN, RATE, READOUT, TRAIN


HERE = Path(__file__).resolve().parent
ROUNDS = 8
START = '''
import "std/curriculum" as U;
U.create(input.bank)
'''
STEP = '''
import "std/curriculum" as U;
fn examine(name) { input.tests[name] }
await U.step(input.state,input.rows,examine,input.probes,input.review,budget=input.budget,rate=input.rate)
'''


def channels():
    def product(points):
        return [dict(x=[x, y], y=x*y) for x, y in points]

    jobs = {name: lesson(name, gain) for name, gain in GAINS.items()}
    jobs['fault'] = dict(name='fault', train=product(TRAIN), holdout=product(HOLDOUT))
    return jobs


def study():
    programs = {s: ProgramBundle(s) for s in (CREATE, START, STEP, LEARN, COMPACT, READOUT)}

    def run(source, **args):
        return Evaluator().run(programs[source], {'input': args})

    jobs = channels()
    tasks = list(jobs)
    initial = run(CREATE, capacity=CAPACITY)

    def observe(names):
        rows = [dict(x=[x, y], signals={n: jobs[n]['train'][i]['y'] for n in names})
                for i, (x, y) in enumerate(TRAIN)]
        return dict(rows=rows, tests={n: jobs[n]['holdout'] for n in names},
                    probes=PROBES, review=REVIEW, budget=BUDGET, rate=RATE)

    windows = [observe(['diff']), observe(tasks)]

    def summary(history, bank):
        return dict(history=history, bank=bank, updates=sum(t['updates'] for t in history))

    def curriculum(mode):
        state = run(START, bank=initial)
        history = []
        for turn in range(ROUNDS):
            if mode == 'forget' and turn:
                state = run(START, bank=state['bank'])
            result = run(STEP, state=state, **windows[min(turn, 1)])
            history.append(result)
            state = result['state']
            # Here the only remaining channels are the refused product
            # and a task that just ran out of space. Freeze this snapshot.
            if result['action'] == 'retain' or (mode == 'freeze' and result['reason'] == 'capacity'):
                break
        return summary(history, state['bank'])

    arms = {k: curriculum(k) for k in ('adaptive', 'forget', 'freeze')}

    # Share deterministic prefix work between permutations. Charge each
    # order for all of its rounds, including rejected gradient updates.
    @lru_cache(maxsize=None)
    def trial(snapshot, name):
        state = json.loads(snapshot)
        if name is None:
            return run(COMPACT, state=state, probes=PROBES, review=REVIEW)
        return run(LEARN, state=state, task=jobs[name], rate=RATE, budget=BUDGET)

    def fixed_order(order):
        bank = initial
        history = []
        pending = list(order)
        attempted = set()
        compact = False
        while pending and len(history) < ROUNDS:
            name = pending[0]
            result = trial(json.dumps(bank), None if compact else name)
            history.append(dict(name=name, reason=result['reason'], accepted=result['accepted'],
                                operation=result.get('operation', 'compact'), updates=result.get('updates', 0)))
            bank = result['state']
            if compact:
                compact = False
                if result['accepted']:
                    continue
            elif result['reason'] == 'capacity' and bank['generation'] not in attempted:
                attempted.add(bank['generation'])
                compact = True
                continue
            pending.pop(0)
        return dict(order=order, **summary(history, bank))

    fixed = [fixed_order(['diff', *order]) for order in permutations(tasks[1:])]

    # The audit inputs and target functions never enter a planning window.
    audit = [[x, y] for x in (-5, 0.5, 5) for y in (-3, 0, 1.5, 4)]
    targets = {name: [x+gain*y for x, y in audit] for name, gain in GAINS.items()}
    targets['fault'] = [x*y for x, y in audit]

    @lru_cache(maxsize=None)
    def measure(snapshot):
        state = json.loads(snapshot)
        names = list(state['routes'])
        readings = []
        for i in range(0, len(audit), 4):
            readings.extend(run(READOUT, state=state, names=names, points=audit[i:i+4]))
        predictions = {name: [r['outputs'][name] for r in readings] for name in names}
        hits = {name: sum(a == b for a, b in zip(predictions.get(name, []), ys))
                for name, ys in targets.items()}
        return dict(predictions=predictions, hits=hits, passed=[n for n in tasks if hits[n] == len(audit)])

    for arm in [*arms.values(), *fixed]:
        arm['audit'] = measure(json.dumps(arm['bank']))
    return dict(initial=initial, windows=windows, rounds=ROUNDS, arms=arms, fixed=fixed, audit=audit,
                targets=targets, tasks=tasks)


def report(data, path):
    def score(arm):
        return dict(passed=len(arm['audit']['passed']), updates=arm['updates'], turns=len(arm['history']),
                    modules=len(arm['bank']['modules']))

    arm = data['arms']['adaptive']
    timeline = [dict(name=t['name'], gap=t['gap'], gaps=t['gaps'], operation=t['operation'],
                     reason=t['reason'], updates=t['updates'], generation=t['state']['bank']['generation'],
                     modules=len(t['state']['bank']['modules'])) for t in arm['history']]
    values = dict(timeline=timeline, scores={key: score(a) for key, a in data['arms'].items()},
                  fixed=[dict(order=a['order'][1:], **score(a)) for a in data['fixed']],
                  tasks=data['tasks'], result=arm['audit'], audit=data['audit'], targets=data['targets'],
                  window=data['windows'][1], rounds=data['rounds'])
    source = (HERE/'curriculum-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': values}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also save an interactive offline report to a new HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
