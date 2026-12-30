"""Test four ways of admitting a fourth sensor task to a full three-module bank."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle
from .plasticity_study import BUDGET, CAPACITY, CREATE, LEARN, RATE, READOUT, TRAIN


HERE = Path(__file__).resolve().parent
COMPACT = '''
import "std/plasticity" as P;
P.compact(input.state,input.probes,input.review)
'''
UNGUARDED = '''
import "std/plasticity" as P;
P.compact(input.state,input.probes,input.review,requireSpan=false)
'''
HOLDOUT = ((2, 1), (-2, 2))
GAINS = {'diff': -1, 'x': 0, 'blend': 1, 'heavy': 2}
PROBES = [[3, 0], [0, 3], [-2, 1]]
REVIEW = [[4, -2], [-1, -2]]
AXIS = [[3, 0], [-3, 0]]
ARMS = (
    ('direct', [], []),
    ('shared', PROBES, REVIEW),
    ('guarded', AXIS, REVIEW),
    ('blind', AXIS, [[4, 0], [-4, 0]]),
)


def lesson(name, gain):
    def samples(points):
        return [dict(x=[x, y], y=x + gain*y) for x, y in points]

    return dict(name=name, train=samples(TRAIN), holdout=samples(HOLDOUT))


def study():
    programs = {s: ProgramBundle(s) for s in (CREATE, LEARN, READOUT, COMPACT, UNGUARDED)}

    def run(source, **args):
        return Evaluator().run(programs[source], {'input': args})

    def learn(state, job):
        return run(LEARN, state=state, task=job, rate=RATE, budget=BUDGET)

    tasks = [lesson(name, gain) for name, gain in GAINS.items()]
    initial = run(CREATE, capacity=CAPACITY)
    bank = initial
    history = []
    for task in tasks[:-1]:
        step = learn(bank, task)
        history.append(step)
        bank = step['state']

    arms = {}
    for name, probes, review in ARMS:
        source = UNGUARDED if name == 'blind' else COMPACT
        plan = run(source, state=bank, probes=probes, review=review) if probes else None
        current = plan['state'] if plan else bank
        arms[name] = dict(probes=probes, review=review, plan=plan, result=learn(current, tasks[-1]))

    # Repeat the blind condition without the experimental opt-out.
    default = run(COMPACT, state=bank, probes=arms['blind']['probes'], review=arms['blind']['review'])

    # No audit output is available until *all* training and review calls finish.
    audit = [[x, y] for x in (-5, 0.5, 5) for y in (-3, 0, 1.5, 4)]
    targets = {name: [x+gain*y for x, y in audit] for name, gain in GAINS.items()}

    def measure(state):
        names = list(state['routes'])
        # Each fresh evaluator stays within the default execution budget.
        readings = []
        for i in range(0, len(audit), 6):
            readings.extend(run(READOUT, state=state, names=names, points=audit[i:i+6]))
        predictions = {name: [r['outputs'][name] for r in readings] for name in names}
        hits = {name: sum(a == b for a, b in zip(predictions.get(name, []), ys))
                for name, ys in targets.items()}
        return dict(predictions=predictions, hits=hits, correct=[k for k in hits if hits[k] == len(audit)],
                    active=[r['active'] for r in readings])

    before = measure(bank)
    for arm in arms.values():
        final = measure(arm['result']['state'])
        arm['audit'] = final
        arm['preserved'] = [k for k, ys in before['predictions'].items() if final['predictions'].get(k) == ys]
    return dict(initial=initial, tasks=tasks, rate=RATE, budget=BUDGET, history=history,
                audit=audit, targets=targets, before=before, arms=arms, default=default)


def report(data, path):
    view = {}
    for name, arm in data['arms'].items():
        plan = arm['plan']
        result = arm['result']
        view[name] = dict(probes=arm['probes'], review=arm['review'],
                          decision=plan['reason'] if plan else 'skip',
                          failed=plan['failed'] if plan else [],
                          released=plan['released'] if plan else 0,
                          operation=result['operation'], updates=result['updates'],
                          preserved=len(arm['preserved']), hits=arm['audit']['hits'],
                          passed=len(arm['audit']['correct']))
    shared = data['arms']['shared']
    values = dict(arms=view, prior=data['history'][-1]['state'], plan=shared['plan'],
                  final=shared['result']['state'], default=data['default'],
                  audit=data['audit'], targets=data['targets'],
                  blind=data['arms']['blind']['audit']['predictions'], sample=data['tasks'][0],
                  rate=data['rate'], budget=data['budget'])
    source = (HERE/'consolidation-report.chaos').read_text(encoding='utf-8')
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
