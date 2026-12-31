"""Measure how a learned probe order helps and hurts on the same 12 hidden sensors."""
import argparse
import json
from pathlib import Path

from chaos import Evaluator, Framework
from chaos.example_cli import html_destination, save_html
from chaos.modules import ProgramBundle


HERE = Path(__file__).resolve().parent
PAIRS = ((0, 1), (0, 2), (1, 2))
GAINS = (1, -2, 0.5, -1)
EXAM = ((-2, 3, 4), (3, 2, -1))
AUDIT = ((1, 2, 3), (0, 3, -2), (-1, 0, 4), (-3, 5, 0), (-0.5, 2, -4), (5, -3, 0.25))
ARMS = dict(feedback=1, rotation=1, reset=1, sweep=3)
CREATE = 'import "std/discovery" as D; D.create(3)'
STEP = '''
import "std/discovery" as D;
fn observe(x) { tool("study.read",x) }
fn examine(name) { tool("study.exam",name) }
await D.step(input.state,observe,examine,budget=input.budget)
'''
PREDICT = '''
import "std/plasticity" as P;
let predict = P.compile(input.bank,"sensor");
map(predict,input.points)
'''


def lesson(program, state, budget, pair, gain):
    # Only the host sees the selected coordinates and scale. The learner
    # receives the same signal name in every lesson, even after a switch.
    readings, tests = [], []
    i, j = pair

    def signal(x):
        return gain*x[i]*x[j]

    def device(name, value):
        if name == 'study.read' and not tests:
            if (len(readings) >= 4+budget or len(value) != 3 or
                    any(x not in (0, 1) for x in value) or sum(value) > 2):
                raise ValueError('Unexpected probe or observation budget exceeded')
            y = signal(value)
            readings.append(dict(x=value, y=y))
            return dict(sensor=y)
        if name == 'study.exam' and value == 'sensor' and not tests:
            tests.extend(dict(x=list(x), y=signal(x)) for x in EXAM)
            return tests
        raise ValueError('Unexpected sensor request or repeated examination')

    args = dict(state=state, budget=budget)
    decision = Evaluator(tool_handler=device).run(program, {'input': args})
    if len(readings) != decision['queries'] or bool(tests) != (decision['reason'] in ('accepted', 'holdout')):
        raise ValueError('Recorded lesson differs from actual device calls')
    # The concurrent references can arrive in any order. Present them in
    # origin/X/Y/Z order and preserve the sequence of adaptive calls.
    readings[:4] = sorted(readings[:4], key=lambda r: r['x'].index(1) if 1 in r['x'] else -1)
    return dict(pair=list(pair), gain=gain, order=state['order'], misses=state['misses'],
                readings=readings, tests=tests, decision=decision)


def study():
    initial = Evaluator().run(CREATE)
    step = ProgramBundle(STEP)
    # The multiset of (pair, gain) tasks is identical. Only order changes.
    schedules = dict(blocks=[(p, k) for p in reversed(PAIRS) for k in GAINS],
                     cycle=[(p, k) for k in GAINS for p in PAIRS])
    streams = {}
    for name, tasks in schedules.items():
        streams[name] = {}
        for arm, budget in ARMS.items():
            state = initial
            trials = []
            for pair, gain in tasks:
                trial = lesson(step, state, budget, pair, gain)
                trials.append(trial)
                if arm == 'feedback':
                    state = trial['decision']['state']
                elif arm == 'rotation':
                    # Ablate only the repeated-miss counter between lessons.
                    state = dict(trial['decision']['state'], misses=0)
            streams[name][arm] = dict(budget=budget, trials=trials)

    # Independent audit after both streams. A retained network from a prior
    # sensor never scores for a lesson in which no model was accepted.
    predict = ProgramBundle(PREDICT)
    points = list(map(list, AUDIT))
    for stream in streams.values():
        for arm in stream.values():
            trials = arm['trials']
            for t in trials:
                r = t['decision']
                i, j = t['pair']
                t['expected'] = [t['gain']*x[i]*x[j] for x in points]
                t['observed'] = None
                if r['accepted']:
                    values = dict(bank=r['state']['bank'], points=points)
                    t['observed'] = Evaluator().run(predict, {'input': values})
                t['passed'] = t['observed'] == t['expected']
            arm['scores'] = dict(queries=sum(len(t['readings']) for t in trials),
                                 probes=sum(len(t['decision']['probes']) for t in trials),
                                 tried=sum(t['decision']['tried'] for t in trials),
                                 exams=sum(bool(t['tests']) for t in trials),
                                 passed=sum(t['passed'] for t in trials))
    return dict(initial=initial, streams=streams, audit=points)


def report(result, path):
    # Keep only display data in the UI. The JSON export includes all checkpoints.
    streams = {}
    for name, stream in result['streams'].items():
        streams[name] = dict(scores={k: arm['scores'] for k, arm in stream.items()}, rows=[])
        for i, t in enumerate(stream['feedback']['trials']):
            rotation = stream['rotation']['trials'][i]
            streams[name]['rows'].append(dict(
                pair=t['pair'], gain=t['gain'], order=t['order'], misses=t['misses'],
                probes=t['decision']['probes'], passed=t['passed'],
                rotation=rotation['decision']['probes'], rotated=rotation['passed'],
                sweep=stream['sweep']['trials'][i]['decision']['probes'],
                reset=stream['reset']['trials'][i]['passed']))
    trials = result['streams']['blocks']['feedback']['trials']
    index, sample = next((i, t) for i, t in enumerate(trials) if t['passed'])
    values = dict(streams=streams, sample=sample, lesson=index+1, audit=result['audit'])
    source = (HERE/'invention-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': values}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also save the interactive report to a new HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    result = study()
    if args.html:
        report(result, destination)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
