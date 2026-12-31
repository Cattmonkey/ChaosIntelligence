"""Compare isolated and sequential learning, then fork the same operators under delayed feedback."""

import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle


HERE = Path(__file__).resolve().parent
TASKS = ('a', 'b', 'c', 'd', 'e', 'f')
TRAIN = ((0, 0), (1, 0), (0, 1), (-2, 2), (2, 1), (-1, -2))
EXAMS = {name: ((3 + i, -2), (-2, 3 + i)) for i, name in enumerate(TASKS)}
AUDIT = ((-1, 4), (3, -3), (2, -1), (-0.5, 2))
ROUTE_POINT = (1.5, 2.5)
PROBES = ((-3.25, 0.5), (1.25, 4.25))
# Each task sees both signs of each axis. Later requests never reuse an input.
DEMAND = tuple(
    ('ef'[i % 2], ((i - 16) / 4, (1 if i % 4 < 2 else -1) * (10 + (i % 5) / 4))) for i in range(32)
)
SHIFT_AFTER = 8

CREATE = 'import "std/architecture" as A; A.create(2)'
STEP = """
import "std/architecture" as A;
fn examine(name) { tool("study.exam",name) }
await A.step(input.state,input.job,examine)
"""
PREDICT = """
import "std/architecture" as A;
let predict = A.compile(input.state,input.name);
map(predict,input.points)
"""
OPERATOR = """
import "std/architecture" as A;
let apply = A.operator(input.state,input.id);
map(apply,input.points)
"""
RUN = 'import "std/architecture" as A; await A.run(input.state,input.name,input.x)'
ASSESS = 'import "std/architecture" as A; A.assess(input.state,input.sample)'
DESCRIBE = 'import "std/architecture" as A; A.describe(input)'


def measure(name, point):
    """Only this instrument defines the target values."""
    x, y = point
    a, b, c, d = x * x, y * y, max(0, x), max(0, y)
    return dict(a=a, b=b, c=c, d=d, e=a + d, f=b + c)[name]


def lesson(program, state, name, veto=False):
    rows = [dict(x=list(p), y=measure(name, p)) for p in TRAIN]
    requests = []

    def examine(tool, target):
        if tool != 'study.exam' or requests or target != name:
            raise ValueError('Unexpected or repeated examination')
        tests = [dict(x=list(p), y=measure(name, p)) for p in EXAMS[name]]
        if veto:
            tests[-1]['y'] += 1
        requests.append(tests)
        return tests

    args = dict(state=state, job=dict(name=name, train=rows))
    decision = Evaluator(tool_handler=examine).run(program, {'input': args})
    if decision['accepted'] and not requests:
        raise ValueError('Accepted a function without independent examination')
    return dict(job=args['job'], requests=requests, decision=decision)


def study():
    initial = Evaluator().run(CREATE)
    step, predict, run, assess, describe = map(
        ProgramBundle, (STEP, PREDICT, RUN, ASSESS, DESCRIBE)
    )

    def summary(state):
        return Evaluator().run(describe, {'input': state})

    def predictions(state, name, points):
        args = dict(state=state, name=name, points=list(map(list, points)))
        return Evaluator().run(predict, {'input': args})

    def audit(state, name):
        observed = predictions(state, name, AUDIT)
        expected = [measure(name, p) for p in AUDIT]
        return dict(expected=expected, observed=observed, passed=observed == expected)

    def route(state, name):
        args = dict(state=state, name=name, x=list(ROUTE_POINT))
        return Evaluator().run(run, {'input': args})

    learned = initial
    sequence, isolated = [], []
    for name in TASKS:
        for arm, base in ((sequence, learned), (isolated, initial)):
            trial = lesson(step, base, name)
            r = trial['decision']
            trial['audit'] = audit(r['state'], name) if r['accepted'] else None
            arm.append(trial)
        learned = sequence[-1]['decision']['state']

    # A single changed examination label on a fork, never used to retry training.
    veto = lesson(step, sequence[-2]['decision']['state'], TASKS[-1], veto=True)

    before = summary(learned)
    operator = ProgramBundle(OPERATOR)
    probes = []
    for op in before['operators']:
        points = [list(p[: op['arity']]) for p in PROBES]
        args = dict(state=learned, id=op['id'], points=points)
        outputs = Evaluator().run(operator, {'input': args})
        probes.append(dict(id=op['id'], points=points, outputs=outputs))

    def follow(condition):
        # All branches start together. The frozen branch predicts on the same
        # points, but never sends any of those outcomes back to the learner.
        state = learned
        snapshots = [dict(count=0, graph=before)]
        frozen = {}
        if condition == 'frozen':
            # Bundle queries in small batches under the normal evaluator limit.
            for name in ('e', 'f'):
                points = [p for n, p in DEMAND if n == name]
                for j in range(0, len(points), 8):
                    batch = points[j : j + 8]
                    frozen.update(zip(batch, predictions(state, name, batch)))
        log = []
        for i, (name, point) in enumerate(DEMAND, 1):
            offset = int(condition == 'shift' and name == 'e' and i > SHIFT_AFTER)
            sample = dict(name=name, x=list(point), y=measure(name, point) + offset)
            if condition == 'frozen':
                prediction = frozen[point]
                event = dict(prediction=prediction, correct=prediction == sample['y'], credited=[])
            else:
                result = Evaluator().run(assess, {'input': dict(state=state, sample=sample)})
                state = result['state']
                event = {k: result[k] for k in ('prediction', 'correct', 'credited')}
            log.append(dict(sample=sample, offset=offset, **event))
            if i % 8 == 0:
                snapshots.append(dict(count=i, graph=before if frozen else summary(state)))
        return dict(
            log=log,
            snapshots=snapshots,
            state=state,
            routes={name: route(state, name) for name in ('e', 'f')},
            retained={name: audit(state, name) for name in TASKS},
        )

    return dict(
        initial=initial,
        probes=probes,
        sequence=sequence,
        isolated=isolated,
        veto=veto,
        auditPoints=list(map(list, AUDIT)),
        routePoint=list(ROUTE_POINT),
        shiftAfter=SHIFT_AFTER,
        branches={key: follow(key) for key in ('frozen', 'clean', 'shift')},
    )


def report(result, path):
    src = (HERE / 'architecture-report.chaos').read_text(encoding='utf-8')
    # Keep the full state only in the JSON. Reports never re-run the learner.
    lessons = []
    for t, cold in zip(result['sequence'], result['isolated']):
        r = t['decision']
        lessons.append(
            dict(
                name=t['job']['name'],
                rows=t['job']['train'],
                mode=r['plan']['mode'],
                budget=r['plan']['budget'],
                tried=r['tried'],
                operation=r['operation'],
                candidates=r['candidates'],
                coldCandidates=cold['decision']['candidates'],
                coldBudget=cold['decision']['plan']['budget'],
                operator=r['operator'],
                passed=t['audit'] is not None and t['audit']['passed'],
                coldPassed=cold['audit']['passed'] if cold['audit'] else None,
            )
        )
    last, veto = result['sequence'][-1], result['veto']
    exam = dict(
        clean=last['requests'][0],
        veto=veto['requests'][0],
        passed=last['decision']['accepted'],
        adopted=veto['decision']['accepted'],
    )
    args = {k: result[k] for k in ('auditPoints', 'routePoint', 'shiftAfter', 'probes')}
    branches = result['branches']
    normal = branches['clean']
    args.update(
        graph=normal['snapshots'][-1]['graph'],
        before=normal['snapshots'][0]['graph'],
        normal=normal['log'],
        shifted=branches['shift']['log'],
        routes={k: b['routes'] for k, b in branches.items()},
        hits={k: sum(x['correct'] for x in b['log']) for k, b in branches.items()},
        retained={
            k: {n: r['passed'] for n, r in b['retained'].items()} for k, b in branches.items()
        },
        outputs={n: r['observed'] for n, r in normal['retained'].items()},
        snapshots=[
            dict(
                count=s['count'],
                active={
                    k: [
                        link['name']
                        for link in b['snapshots'][i]['graph']['links']
                        if link['active']
                    ]
                    for k, b in branches.items()
                },
            )
            for i, s in enumerate(normal['snapshots'])
        ],
    )
    args.update(lessons=lessons, exam=exam)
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
