"""Run one incremental sensor curriculum and four independent stress tests offline."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle


HERE = Path(__file__).resolve().parent
RATE = 0.5
CAPACITY = 3
BUDGET = 4
TRAIN = ((1, 0), (-1, 0), (0, 1), (0, -1))
HOLDOUT = ((2, 1), (-2, 2), (1, -2))
AUDIT = ((-5, 1), (-3, 2), (0, -3), (0.5, 4), (3, -1), (4, -2))
CURRICULUM = (
    ('x', '横向', 1, 0),
    ('y', '纵向', 0, 1),
    ('sum', '合计', 1, 1),
    ('backup', '横向备份', 1, 0),
    ('diff', '差值', 1, -1),
    ('blend', '加权合计', 1, 0.5),
    ('heavy', '纵向加倍', 1, 2),
)
ARMS = ('shared', 'independent', 'overwrite', 'frozen')
CREATE = '''
import "std/neural" as N;
import "std/plasticity" as P;
P.create([N.dense([[0,0]],[0])],capacity=input.capacity)
'''
LEARN = '''
import "std/plasticity" as P;
await P.learn(input.state,input.task,rate=input.rate,tolerance=0,budget=input.budget)
'''
BASELINES = '''
import "std/neural" as N;
let independent = N.adapt(input.seed,input.train,rate=input.rate);
let overwrite = N.adapt(input.previous,input.train,rate=input.rate);
{independent:independent,overwrite:overwrite}
'''
PREDICT = '''
import "std/neural" as N;
map(fn(model) { map(fn(x) { N.predict(model,x) },input.points) },input.models)
'''
READOUT = '''
import "std/plasticity" as P;
let predict = P.readout(input.state,input.names);
map(predict,input.points)
'''


def task(name, a, b, limit=None):
    def samples(points):
        rows = []
        for x, y in points:
            value = a*x + b*y
            if limit is not None:
                value = min(limit, max(-limit, value))
            rows.append(dict(x=[x, y], y=value))
        return rows

    return (dict(name=name, train=samples(TRAIN), holdout=samples(HOLDOUT)),
            [row['y'] for row in samples(AUDIT)])


def study():
    # A new evaluator per invocation, including on the alternate branches.
    # Only the learned state and the current task cross the training boundary.
    programs = {s: ProgramBundle(s) for s in (CREATE, LEARN, BASELINES, PREDICT, READOUT)}

    def run(source, **values):
        return Evaluator().run(programs[source], {'input': values})

    def learn(state, job, budget):
        return run(LEARN, state=state, task=job, rate=RATE, budget=budget)

    points = list(map(list, AUDIT))
    start = run(CREATE, capacity=CAPACITY)
    state = start
    previous = start['seed']
    independent, stages, expected = [], [], {}
    for name, label, a, b in CURRICULUM:
        job, target = task(name, a, b)
        result = learn(state, job, BUDGET)
        state = result['state']
        controls = run(BASELINES, seed=start['seed'], previous=previous,
                       train=job['train'], rate=RATE)
        previous = controls['overwrite']
        independent.append(controls['independent'])
        expected[name] = target

        # Audit every stage on the same extrapolation grid. No trajectory,
        # independent score or prediction ever goes back into a training call.
        probes = run(READOUT, state=state, names=list(state['routes']), points=points)
        learned = {k: [p['outputs'][k] for p in probes] for k in state['routes']}
        direct = run(PREDICT, models=independent, points=points)
        latest, = run(PREDICT, models=[previous], points=points)
        predictions = dict(shared=learned, independent=dict(zip(expected, direct)),
                           overwrite=dict.fromkeys(expected, latest), frozen=dict.fromkeys(expected, direct[0]))
        costs = dict(shared=result['updates'], independent=len(job['train']), overwrite=len(job['train']),
                     frozen=0 if stages else len(job['train']))
        sizes = dict(shared=len(state['modules']), independent=len(independent), overwrite=1, frozen=1)
        scores = {}
        for arm, values in predictions.items():
            correct = [k for k, ys in expected.items() if values.get(k) == ys]
            scores[arm] = dict(correct=correct, models=sizes[arm], updates=costs[arm],
                               totalUpdates=sum(s['scores'][arm]['updates'] for s in stages) + costs[arm])
        stages.append(dict(label=label, weights=[a, b], task=job, result=result, controls=controls,
                           active=[p['active'] for p in probes], predictions=predictions, scores=scores))

    # Fork the same two-module snapshot. Saturation at 1 and 3 is invisible
    # to training. Only the tighter limit is detectable on the holdout.
    fork = stages[1]['result']['state']
    checks = []
    for name, a, b, limit, budget in [('sum0', 1, 1, None, 0), ('blend0', 1, 0.5, None, 0),
                                     ('clip1', 1, 0, 1, 0), ('clip3', 1, 0, 3, 0)]:
        job, target = task(name, a, b, limit)
        result = learn(fork, job, budget)
        actual = None
        if result['accepted']:
            samples = run(READOUT, state=result['state'], names=[name], points=points)
            actual = [p['outputs'][name] for p in samples]
        checks.append(dict(task=job, limit=limit, budget=budget, result=result,
                           expected=target, predicted=actual))
    return dict(initial=start, rate=RATE, budget=BUDGET, audit=points, expected=expected,
                stages=stages, checks=checks)


def report(data, path):
    # Keep raw network snapshots and per-point predictions in JSON.
    stages = []
    for stage in data['stages']:
        result = stage['result']
        correct = {k: len(v['correct']) for k, v in stage['scores'].items()}
        stages.append(dict(label=stage['label'], name=stage['task']['name'], weights=stage['weights'],
                           operation=result['operation'], tried=result['tried'], updates=result['updates'],
                           active=len(stage['active'][0]), correct=correct))
    final = data['stages'][-1]
    checks = []
    for check in data['checks']:
        result, values = check['result'], check['predicted']
        checks.append(dict(operation=result['operation'], reason=result['reason'],
                           errors=result['errors'], expected=check['expected'], predicted=values,
                           exact=0 if values is None else sum(x == y for x, y in zip(values, check['expected']))))
    view = dict(stages=stages, checks=checks, scores=final['scores'], audit=data['audit'],
                prefixUpdates=data['stages'][-2]['scores']['independent']['totalUpdates'],
                state=final['result']['state'], budget=data['budget'], rate=data['rate'])
    source = (HERE / 'plasticity-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': view}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also save an offline report in a new HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
