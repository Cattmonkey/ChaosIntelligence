"""Compare online synthesis with two fixed policies on paired instrument streams."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework, Settings
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle

HERE = Path(__file__).resolve().parent
LIMIT = 4
AUDIT = (-10, -5, -1, 4, 7, 8, 12)
ARMS = ('adaptive', 'inherit', 'fresh')
ONLINE = '''
import "std/strategy" as S;
import "std/induction" as I;
let state = if input.state == null { S.create(input.limit) } else { input.state };
await I.practice(state,input.task,input.library)
'''
FIXED = '''
import "std/induction" as I;
await I.assess(input.task,input.library,budget=input.limit)
'''
FORECAST = '''
import "std/induction" as I;
map(I.compile(input.steps),input.points)
'''


def sensor_task(turn, shifted, order):
    """Only readings and a prior cross the search boundary, never the regime."""
    period, slot = divmod(turn - 1, 4)
    position = order[slot]
    m, b = 3 + position, 1 + period
    signed = shifted and period == 1
    ceiling = 4*m + b if position == 2 else None

    def sensor(x):
        y = m*x + b
        value = y if signed else abs(y)
        return value if ceiling is None else min(ceiling, value)

    def rows(points):
        return [dict(input=x, expect=sensor(x)) for x in points]

    train = (-2, 0, 1, 2, 6) if ceiling else (1, 2, 3)
    # Every fourth acceptance check is deliberately blind to the sign.
    holdout = (5, 6) if position == 3 else (-3, 5)
    if set(train) & set(holdout) or set(AUDIT) & (set(train) | set(holdout)):
        raise ValueError('Training, acceptance and audit inputs must be disjoint')
    task = dict(name='sensor', train=rows(train), holdout=rows(holdout))
    library = {'prior': [['mul', m], ['add', b], ['abs']]}
    return dict(turn=turn, task=task, library=library, signed=signed, ceiling=ceiling), sensor


def run_round(app, arm, trial, state=None):
    # Fixed arms never get the strategy state. Each call runs exactly one search.
    brief = dict(task=trial['task'], library={} if arm == 'fresh' else trial['library'], limit=LIMIT)
    if arm == 'adaptive':
        brief['state'] = state
    result = app.start(arm, 1, brief, mode='source').result(45)
    plan = result['plan'] if arm == 'adaptive' else dict(mode=arm, budget=LIMIT)
    search = result['search']
    if not 1 <= search['tried'] == len(search['trace']) <= plan['budget'] <= LIMIT:
        raise ValueError('Incorrect candidate count or budget')
    if (result['outcome'] == 'passed') != (result['steps'] is not None):
        raise ValueError('Only accepted programs may reach independent testing')
    return dict(plan=plan, outcome=result['outcome'], steps=result['steps'],
                tried=search['tried'], trace=search['trace']), result.get('policy')


def measure(app, forecast, shifted, order, controls=None):
    history = []
    state = None
    for turn in range(1, 13):
        t, sensor = sensor_task(turn, shifted, order)
        adaptive, state = run_round(app, 'adaptive', t, state)
        row = dict(mode=adaptive['plan']['mode'], budget=adaptive['plan']['budget'],
                   tried=adaptive['tried'], outcome=adaptive['outcome'])
        if state['turn'] != turn or state['history'][-1] != row:
            raise ValueError('Online history does not match the executed search')
        t.update(adaptive=adaptive, policy=state)
        for arm in ARMS[1:]:
            if controls is None:
                t[arm], _ = run_round(app, arm, t)
            else:
                # Fixed policies have no history. Reuse only identical tasks.
                fixed = controls[turn-1]
                if fixed['task'] != t['task'] or fixed['library'] != t['library']:
                    raise ValueError('Cannot compare different tasks')
                t[arm] = dict(fixed[arm])
        reference = t[adaptive['plan']['mode']]
        if adaptive['trace'] != reference['trace'][:adaptive['plan']['budget']]:
            raise ValueError('Adaptive search diverged from its selected policy')
        # All decisions for this turn are now frozen. No audit feedback to state.
        t['expected'] = list(map(sensor, AUDIT))
        for arm in ARMS:
            run = t[arm]
            steps = run['steps']
            run['predicted'] = None if steps is None else Evaluator().run(
                forecast, {'input': dict(steps=steps, points=list(AUDIT))})
            run['exact'] = run['predicted'] == t['expected']
        history.append(t)
    return history


def scores(trials):
    def summary(runs):
        return dict(exact=sum(r['exact'] for r in runs),
                    mistakes=sum(r['outcome'] == 'passed' and not r['exact'] for r in runs),
                    rejected=sum(r['outcome'] == 'rejected' for r in runs),
                    exhausted=sum(r['outcome'] == 'exhausted' for r in runs),
                    unresolved=sum(r['outcome'] == 'unresolved' for r in runs),
                    tried=sum(r['tried'] for r in runs),
                    budget=sum(r['plan']['budget'] for r in runs),
                    inherited=sum(r['plan']['mode'] == 'inherit' for r in runs))
    return {arm: summary([t[arm] for t in trials]) for arm in ARMS}


def study():
    streams = []
    forecast = ProgramBundle(FORECAST)
    with Framework(settings=Settings(':memory:')) as app:
        for arm in ARMS:
            app.create_project(arm, source=ONLINE if arm == 'adaptive' else FIXED, capabilities=[])
        for name, shifted in [('稳定', False), ('切换', True)]:
            trials = measure(app, forecast, shifted, (0, 1, 2, 3))
            # Move each capped reading to first position, leaving the task
            # set and sign changes intact. Restart the policy for this run.
            swapped = [trials[base+i] for base in (0, 4, 8) for i in (2, 1, 0, 3)]
            reordered = measure(app, forecast, shifted, (2, 1, 0, 3), swapped)
            streams.append(dict(name=name, trials=trials, scores=scores(trials),
                                reordered=reordered, sensitivity=scores(reordered)))
    all_trials = [t for s in streams for t in s['trials']]
    return dict(limit=LIMIT, audit=list(AUDIT), total=len(all_trials),
                scores=scores(all_trials), streams=streams)


def report(packet, path):
    source = (HERE / 'strategy-report.chaos').read_text(encoding='utf-8')

    # Leave raw candidate traces in JSON to stay within the UI input budget.
    def view(t):
        row = {k: t[k] for k in ('turn', 'task', 'library', 'signed', 'ceiling', 'expected')}
        for arm in ARMS:
            row[arm] = {k: t[arm][k] for k in ('plan', 'outcome', 'tried', 'predicted', 'exact')}
        return row

    streams = [dict(name=s['name'], trials=list(map(view, s['trials'])), scores=s['scores'],
                    sensitivity=s['sensitivity'], reordered=list(map(view, s['reordered'])))
               for s in packet['streams']]
    return save_html(Framework.evaluate(source, {'input': dict(packet, streams=streams)}), path)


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
