"""Learn a small decision tree from recorded tasks, then freeze it for two transfer tests."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Final, Framework, ProviderSpec, Registry, Settings
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle

HERE = Path(__file__).resolve().parent
BUDGET = 4
AUDIT = (-10, -4, -1, 0, 6, 8)
ARMS = ('learned', 'fresh', 'inherit', 'observe')
EPISODE = '''
import "std/cognition" as C;
await C.episode(input.id,input.signals,input.task,input.library,input.readings,budget=input.budget)
'''
EVOLVE = '''
import "std/cognition" as C;
await C.evolve(input.state,input.training,input.review)
'''
RUN = '''
import "std/cognition" as C;
agent sensor { provider:"fixture.meter", tools:[] }
let controller = if input.arm == "learned" { input.state } else { C.create(input.arm) };
await C.run(controller,input.signals,input.task,input.library,input.pool,sensor,budget=input.budget)
'''
FORECAST = '''
import "std/induction" as I;
map(I.compile(input.steps),input.points)
'''

# Each triple describes a separate simulated instrument. Only the first
# two installation attributes are visible at planning time.
# (replacement board, newer chassis, signed output)
OLD = (False, False, False)
NEW = (False, True, True)
MIXED = [(True, modern, signed) for modern in (False, True) for signed in (False, True)]
LESSONS = [
    ([OLD, OLD] + MIXED, [OLD, MIXED[1], MIXED[2]]),
    ([OLD, NEW, MIXED[1], MIXED[2]], [OLD, NEW, MIXED[0]]),
    ([OLD, (False, False, True), NEW, (False, True, False)], [(False, False, True), NEW]),
]
TRANSFER = [OLD, NEW] + MIXED + [NEW, OLD]


def instrument(serial, layout):
    replaced, modern, signed = layout
    m, b = 3 + serial, 1 + serial % 2

    def sensor(x):
        value = m*x+b
        return value if signed else abs(value)

    def rows(xs):
        return [dict(input=x, expect=sensor(x)) for x in xs]

    return dict(id='meter-' + str(serial), signals=dict(replaced=replaced, modern=modern),
                task=dict(name='calibrate', train=rows((1, 2, 3)), holdout=rows((-3, 5))),
                library=dict(previous=[['mul', m], ['add', b], ['abs']]),
                readings=rows((4, -2)), budget=BUDGET), sensor


def teach(app):
    state = Framework.evaluate('import "std/cognition" as C; C.create("abstain")')
    stages = []
    serial = 0
    for lessons, checks in LESSONS:
        summaries = dict(training=[], review=[])
        for key, devices in [('training', lessons), ('review', checks)]:
            for layout in devices:
                serial += 1
                data, _ = instrument(serial, layout)
                summary = app.start('episode', 1, data, mode='source').result(45)
                summaries[key].append(summary)
        result = app.start('evolve', 1, dict(state=state, **summaries), mode='source').result(45)
        stages.append(dict(parent=state, **summaries, **result))
        state = result['state']
    return stages


def measure(app, forecast, state, reverse, readings, calls):
    trials = []
    for index, (replaced, modern, signed) in enumerate(TRANSFER, 1):
        # Distinct slopes for training, review and both transfer cohorts.
        serial = (200 if reverse else 100) + index
        actual = not signed if reverse else signed
        data, sensor = instrument(serial, (replaced, modern, actual))
        readings.clear()
        readings.update({row['input']: row['expect'] for row in data.pop('readings')})
        brief = dict(signals=data['signals'], task=data['task'], library=data['library'],
                     pool=list(readings), budget=BUDGET)
        trial = dict(id=data['id'], **brief)
        for arm in ARMS:
            calls.clear()
            request = dict(brief, arm=arm, state=state if arm == 'learned' else None)
            run = app.start('run', 1, request, mode='source').result(45)
            if calls != [r['input'] for r in run['history']] or len(calls) != run['queries']:
                raise ValueError('Observer calls disagree with the measurement log')
            trial[arm] = run

        # Neither the regime nor the audit goes into any controller or update.
        trial.update(signed=actual, expected=list(map(sensor, AUDIT)))
        for arm in ARMS:
            run = trial[arm]
            run['predicted'] = None if run['steps'] is None else Evaluator().run(
                forecast, {'input': dict(steps=run['steps'], points=list(AUDIT))})
            run['exact'] = run['predicted'] == trial['expected']
        trials.append(trial)

    def summary(arm):
        runs = [t[arm] for t in trials]
        return dict(exact=sum(r['exact'] for r in runs),
                    tried=sum(r['tried'] for r in runs),
                    queries=sum(r['queries'] for r in runs),
                    rejected=sum(r['outcome'] == 'rejected' for r in runs))

    return dict(reversed=reverse, trials=trials, scores={arm: summary(arm) for arm in ARMS})


def study():
    readings, calls = {}, []

    def observe(request, context):
        x = request.input
        if type(x) is not int or x not in readings or calls:
            raise ValueError('Expected one permitted integer measurement')
        calls.append(x)
        return Final(readings[x])

    registry = Registry()
    registry.register_provider(ProviderSpec('fixture.meter', observe))
    forecast = ProgramBundle(FORECAST)
    with Framework(settings=Settings(':memory:'), registry=registry) as app:
        for project, source in [('episode', EPISODE), ('evolve', EVOLVE), ('run', RUN)]:
            app.create_project(project, source=source, capabilities=[])
        stages = teach(app)
        state = stages[-1]['state']
        groups = [measure(app, forecast, state, reverse, readings, calls) for reverse in (False, True)]
    return dict(stages=stages, state=state, groups=groups, audit=list(AUDIT), budget=BUDGET)


def report(data, path):
    source = (HERE / 'cognition-report.chaos').read_text(encoding='utf-8')
    # The JSON file retains raw observations. Keep the UI input small.
    groups = []
    for group in data['groups']:
        rows = [dict(id=t['id'], signals=t['signals'], signed=t['signed'], route=t['learned']['route'],
                     queries=t['learned']['queries'], exact=t['learned']['exact']) for t in group['trials']]
        groups.append(dict(scores=group['scores'], rows=rows))
    stages = [{k: s[k] for k in ('trainingBefore', 'trainingAfter', 'operation', 'accepted', 'before', 'after',
                                  'improved', 'regressed', 'candidate', 'state')} for s in data['stages']]
    view = dict(groups=groups, stages=stages, state=data['state'], audit=data['audit'], budget=data['budget'])
    return save_html(Framework.evaluate(source, {'input': view}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also export an offline HTML report at a new path')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
