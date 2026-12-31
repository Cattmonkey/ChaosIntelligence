"""Separate learning, independent tests and later use of a learned function graph."""

import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle


HERE = Path(__file__).resolve().parent
CHANNELS = ('energy', 'load', 'risk')
TRAIN = ((0, 0), (1, 0), (0, 1), (-2, 2), (2, 1), (-1, -2))
EXAMS = (((-2, 0), (1, -1)), ((3, 1), (0, -2)), ((1, 3), (-3, 2)))
AUDIT = ((-1, 4), (3, -3), (2, -1), (-0.5, 2))
DEMAND = ((3, 4), (-2, -3), (0, 5), (1, -4), (2, -5), (-3, -1), (4, 1), (0.5, -1))
PROBES = ((0, 2), (2, 0), (1, 2), (-1, 1))
USE = (2, 3)
BLIND = ((3, -2), (-2, 1), (0, 3))
RETEST = ((2, 4), (0, -1), (-1, 2), (-1.5, 0.5))
LIMIT = 48

CREATE = 'import "std/growth" as G; G.create(2)'
STEP = """
import "std/growth" as G;
fn examine(name) { tool("study.exam",name) }
await G.step(input.state,input.rows,examine,limit=input.limit)
"""
PREDICT = """
import "std/growth" as G;
let run = G.compile(input.state,input.name);
map(run,input.points)
"""
PROPOSE = 'import "std/growth" as G; G.propose(input.state,input.probes)'
EXPLORE = """
import "std/growth" as G;
fn examine(goal) { tool("study.blind",goal) }
await G.explore(input.state,input.probes,examine)
"""
ASSESS = 'import "std/growth" as G; G.assess(input.state,input.sample)'
VALUE = 'import "std/growth" as G; G.value(input)'


def measure(name, point):
    """Only the simulated instrument knows which expression produces a channel."""
    a, b = point
    energy = a * a
    load = energy + b
    return dict(energy=energy, load=load, risk=load * load, auxiliary=b * b, total=a + b)[name]


def lesson(program, state, names, exam):
    rows = [dict(x=list(x), signals={name: measure(name, x) for name in names}) for x in TRAIN]
    requests = []

    def examine(tool, name):
        if tool != 'study.exam' or requests or name not in names:
            raise ValueError('Unexpected or repeated examination')
        tests = [dict(x=list(x), y=measure(name, x)) for x in exam]
        requests.append(dict(name=name, tests=tests))
        return tests

    args = dict(state=state, rows=rows, limit=LIMIT)
    decision = Evaluator(tool_handler=examine).run(program, {'input': args})
    if decision['accepted'] and (not requests or requests[0]['name'] != decision['name']):
        raise ValueError('Accepted a function without independent examination')
    return dict(rows=rows, requests=requests, decision=decision)


def follow(initial, shifted, assess, value):
    # Fork the same verified checkpoint. Only incoming labels change.
    state = initial
    log = []
    for i, point in enumerate(DEMAND):
        target = measure('risk', point)
        offset = int(shifted and i in (4, 5))
        sample = dict(name='risk', x=list(point), y=target + offset)
        args = dict(state=state, sample=sample)
        result = Evaluator().run(assess, {'input': args})
        state = result['state']
        stats = Evaluator().run(value, {'input': state})
        log.append(
            dict(
                sample=sample,
                offset=offset,
                prediction=result['prediction'],
                correct=result['correct'],
                credited=result['credited'],
                stats=stats,
            )
        )
    return dict(log=log, state=state)


def promotion(initial, step, assess, predict):
    # Set the external test *before* learning or inspecting either proposal.
    def target(x, y):
        return (x * x + x + y) ** 2

    tests = [dict(x=list(x), y=target(*x)) for x in BLIND]
    expected = [target(*x) for x in RETEST]
    probes = list(map(list, PROBES))
    state = initial
    lessons = []
    for name, exam in zip(('energy', 'auxiliary', 'total'), EXAMS):
        trial = lesson(step, state, [name], exam)
        lessons.append(trial)
        state = trial['decision']['state']

    sample = dict(name='total', x=list(USE), y=sum(USE))
    feedback = Evaluator().run(assess, {'input': dict(state=state, sample=sample)})
    preview, explore = ProgramBundle(PROPOSE), ProgramBundle(EXPLORE)

    def branch(start):
        args = dict(state=start, probes=probes)
        planned = Evaluator().run(preview, {'input': args})
        calls = []

        def blind(tool, goal):
            if tool != 'study.blind' or calls:
                raise ValueError('Unexpected or repeated blind test')
            calls.append(goal)
            return tests

        r = Evaluator(tool_handler=blind).run(explore, {'input': args})
        if calls != [planned] or r['goal'] != planned:
            raise ValueError('Examined a different proposal than previewed')
        observed = None
        if r['accepted']:
            query = dict(state=r['state'], name=r['name'], points=list(map(list, RETEST)))
            observed = Evaluator().run(predict, {'input': query})
        return dict(goal=planned, decision=r, observed=observed, passed=observed == expected)

    return dict(
        lessons=lessons,
        sample=sample,
        feedback=feedback,
        probes=probes,
        tests=tests,
        points=list(map(list, RETEST)),
        expected=expected,
        baseline=branch(state),
        updated=branch(feedback['state']),
    )


def study():
    initial = Evaluator().run(CREATE)
    step = ProgramBundle(STEP)
    # Only the autonomous arm sees several possible goals. All controls
    # receive the exact target in the final round and have the same budget.
    arms = {}
    for arm, targets in (
        ('free', (CHANNELS,) * 3),
        ('reset', [(k,) for k in CHANNELS]),
        ('other', [('auxiliary',), ('total',), ('risk',)]),
        ('skip', [('energy',), ('risk',)]),
    ):
        state = initial
        rounds = []
        exams = (EXAMS[0], EXAMS[2]) if arm == 'skip' else EXAMS
        for names, exam in zip(targets, exams):
            trial = lesson(step, state, names, exam)
            rounds.append(trial)
            if arm != 'reset':
                state = trial['decision']['state']
        arms[arm] = rounds

    # Re-run each newly accepted function, using the state that learned it.
    # Test the final graph again to detect changes to earlier capabilities.
    predict = ProgramBundle(PREDICT)
    points = list(map(list, AUDIT))

    def audit(state, name):
        args = dict(state=state, name=name, points=points)
        observed = Evaluator().run(predict, {'input': args})
        expected = [measure(name, p) for p in points]
        return dict(observed=observed, expected=expected, passed=observed == expected)

    for rounds in arms.values():
        for t in rounds:
            r = t['decision']
            t['audit'] = audit(r['state'], r['name']) if r['accepted'] else None
    learned = arms['free'][-1]['decision']['state']
    retained = {node['name']: audit(learned, node['name']) for node in learned['nodes']}
    assess, value = ProgramBundle(ASSESS), ProgramBundle(VALUE)
    before = Evaluator().run(value, {'input': learned})
    demand = {key: follow(learned, key == 'shift', assess, value) for key in ('clean', 'shift')}
    return dict(
        limit=LIMIT,
        initial=initial,
        arms=arms,
        points=points,
        retained=retained,
        before=before,
        demand=demand,
        promotion=promotion(initial, step, assess, predict),
    )


def report(result, path):
    # Only the report's projection is embedded. The JSON retains decisions
    # and checkpoint data to support independent inspection and replay.
    cases = {}
    for arm, trials in result['arms'].items():
        cases[arm] = []
        for t in trials:
            r = t['decision']
            cases[arm].append(
                dict(
                    name=r['name'],
                    reason=r['reason'],
                    tried=r['tried'],
                    gaps=r['gaps'],
                    exams=len(t['requests']),
                    passed=bool(t['audit'] and t['audit']['passed']),
                )
            )
    free = result['arms']['free']
    alternate = result['arms']['skip'][-1]['decision']
    experiment = result['promotion']
    promotion = {k: experiment[k] for k in ('sample', 'tests', 'probes', 'expected', 'points')}
    for branch in ('baseline', 'updated'):
        arm = experiment[branch]
        r = arm['decision']
        promotion[branch] = dict(
            goal=arm['goal'],
            accepted=r['accepted'],
            errors=r['errors'],
            observed=arm['observed'],
            passed=arm['passed'],
        )
    args = dict(
        promotion=promotion,
        cases=cases,
        limit=result['limit'],
        rows=free[0]['rows'],
        alternate=alternate['state']['nodes'][-1] if alternate['accepted'] else None,
        nodes=free[-1]['decision']['state']['nodes'],
        points=result['points'],
        retained=result['retained'],
        before=result['before'],
        clean=result['demand']['clean']['log'],
        shift=result['demand']['shift']['log'],
    )
    src = (HERE / 'growth-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(src, {'input': args}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also export an interactive report to a new HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
