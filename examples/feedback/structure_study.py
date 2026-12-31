"""Replay one blocked curriculum, test a nonlinear module and reuse it at capacity."""
import argparse
import json

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle
from .consolidation_study import GAINS, PROBES, REVIEW
from .curriculum_study import HERE, ROUNDS, START, STEP, channels
from .plasticity_study import BUDGET, CAPACITY, CREATE, RATE, READOUT, TRAIN


EXPLORE = '''
import "std/curriculum" as U;
var calls = [];
fn examine(name) { calls=append(calls,name); input.tests[name] }
let decision = await U.explore(input.state,input.rows,examine,capacity=input.capacity);
{decision:decision,calls:calls}
'''
CROSSED = ((1, 1), (1, -1), (-1, 1), (-1, -1), (2, 0))
EXAM = ((2, 3), (-3, 1))
TRANSFER = ((1, 2), (-1, 2), (2, -1), (-2, -1))
TRANSFER_EXAM = ((3, 1), (-3, -1))


def study():
    programs = {s: ProgramBundle(s) for s in (CREATE, START, STEP, EXPLORE, READOUT)}

    def run(source, **args):
        return Evaluator().run(programs[source], {'input': args})

    # Replay the actual adaptive arm only. No stored parameters or chosen order.
    jobs = channels()
    initial = run(START, bank=run(CREATE, capacity=CAPACITY))
    state = initial
    timeline = []
    for i in range(ROUNDS):
        names = list(jobs) if i else ['diff']
        rows = [dict(x=[x, y], signals={k: jobs[k]['train'][j]['y'] for k in names})
                for j, (x, y) in enumerate(TRAIN)]
        result = run(STEP, state=state, rows=rows, tests={n: jobs[n]['holdout'] for n in names},
                     budget=BUDGET, rate=RATE, probes=PROBES, review=REVIEW)
        state = result['state']
        timeline.append(dict(name=result['name'], reason=result['reason'], updates=result['updates']))
        if result['action'] == 'retain':
            break

    def window(name, signal, points, holdout):
        return dict(rows=[dict(x=[x, y], signals={name: signal(x, y)}) for x, y in points],
                    tests={name: [dict(x=[x, y], y=signal(x, y)) for x, y in holdout]})

    def attempt(start, capacity, points=CROSSED, mismatch=False):
        lesson = window('fault', lambda x, y: x*y, points, EXAM)
        if mismatch:
            lesson['tests']['fault'][-1]['y'] += 1
        return dict(capacity=capacity, **lesson, **run(EXPLORE, state=start, capacity=capacity, **lesson))

    arms = dict(expanded=attempt(state, 4), full=attempt(state, CAPACITY),
                blind=attempt(state, 4, TRAIN), cold=attempt(initial, 4),
                mismatch=attempt(state, 4, mismatch=True))

    # Run the same transfer task before and after growth. Use the regular
    # curriculum with no structural search and no gradient updates.
    learned = arms['expanded']['decision']['state']
    transfer = window('shift', lambda x, y: x*y+x, TRANSFER, TRANSFER_EXAM)
    attempts = [run(STEP, state=s, budget=0, rate=RATE, probes=[], review=[], **transfer)
                for s in (state, learned)]
    transfer['baseline'], transfer['decision'] = attempts
    final = transfer['decision']['state']

    # Construct audit data only after all decisions, with new coordinates.
    audit = [[x, y] for x in (-4, 0.25, 4) for y in (-3, -0.5, 0, 5)]
    targets = {k: [x+gain*y for x, y in audit] for k, gain in GAINS.items()}
    targets.update(fault=[x*y for x, y in audit], shift=[x*y+x for x, y in audit])

    def measure(checkpoint):
        bank = checkpoint['bank']
        names = list(bank['routes'])
        readings = []
        for i in range(0, len(audit), 4):
            readings.extend(run(READOUT, state=bank, names=names, points=audit[i:i+4]))
        values = {k: [r['outputs'][k] for r in readings] for k in names}
        hits = {k: sum(a == b for a, b in zip(values[k], targets[k])) for k in names}
        return dict(values=values, hits=hits, passed=[k for k in names if hits[k] == len(audit)])

    measurements = dict(before=measure(state), learned=measure(learned), final=measure(final))
    return dict(timeline=timeline, prior=state, arms=arms, transfer=transfer,
                audit=audit, targets=targets, measurements=measurements)


def report(data, path):
    arms = data['arms']
    decision = arms['expanded']['decision']
    transfer = data['transfer']['decision']
    baseline = data['transfer']['baseline']
    comparison = {key: dict(capacity=a['capacity'], tried=a['decision']['tried'],
                            reason=a['decision']['reason'], exams=len(a['calls']))
                  for key, a in arms.items()}
    values = dict(baseline=baseline['reason'], arms=comparison, architecture=decision['architecture'],
                  old=data['prior']['bank'], new=transfer['state']['bank'], updates=transfer['updates'],
                  audit=data['audit'],
                  measurements=data['measurements'], targets=data['targets'], rows=arms['expanded']['rows'],
                  blind=arms['blind']['rows'], checks=arms['expanded']['tests']['fault'],
                  errors=decision['errors'], mismatch=arms['mismatch']['decision']['errors'],
                  transfer=data['transfer']['rows'], transferChecks=data['transfer']['tests']['shift'])
    source = (HERE/'structure-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': values}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also save an offline interactive report to a new HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
