"""Exercise the bundled example across processes and audit new integer functions."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from chaos import Framework, Settings
from chaos.example_cli import html_destination, save_html

HERE = Path(__file__).resolve().parent
SOURCE = (HERE / 'library-study.chaos').read_text(encoding='utf-8')
TRAIN = (1, 2, 3)
HOLDOUT = (-2, 4)
AUDIT = (-6, -5, -3, 7, 8, 9)
EXTRA = 7
FRESH = (-10, -1, 0, 5, 6, 10, 20)
FAMILIES = ('线性', '绝对值', '区间外饱和')


def restarts():
    with TemporaryDirectory() as temp:
        args = [sys.executable, '-B', '-m', 'chaos', 'run', '--config', ':memory:',
                '--example', 'library', '--db', str(Path(temp) / 'library.sqlite3')]

        def invoke(*options):
            return json.loads(subprocess.check_output([*args, *options], timeout=60))

        learned = invoke()
        recalled = invoke('--input-json', '-3')
        rejected = invoke('--input-json', '"reject"')
        after = invoke('--input-json', '-3')
        if (learned['status'] != 'stored' or rejected['status'] != 'rejected' or
                learned['revision'] != rejected['revision'] or after != recalled):
            raise ValueError('Unexpected commit, rejection or replay outcome')
        return dict(learn=learned, recall=recalled, rejected=rejected, after=after)


def target(family, slope, offset, x):
    value = slope * x + offset
    if family == '绝对值':
        return abs(value)
    if family == '区间外饱和':
        return min(value, 5 * slope + offset)
    return value


def audit():
    trials = []
    with Framework(settings=Settings(':memory:')) as app:
        app.create_project('study', source=SOURCE, capabilities=['memory.read', 'memory.compare_exchange'])

        def run(**data):
            return app.start('study', 1, data, mode='source').result(30)

        for family in FAMILIES:
            for slope in (2, 3, 4):
                for offset in (-1, 1):
                    def value(x):
                        return target(family, slope, offset, x)

                    def rows(xs):
                        return [dict(input=x, expect=value(x)) for x in xs]

                    key = 'test.' + str(len(trials))
                    task = dict(name='sensor', train=rows(TRAIN), holdout=rows(HOLDOUT))
                    proposal = run(key=key, task=task)
                    scores = run(key=key, name='sensor', train=task['train'], points=list(AUDIT))
                    if scores['revision'] != proposal['revision']:
                        raise ValueError('Library changed between selection and audit')
                    # Give EVERY task the same extra point. Never tell a worker
                    # the family label, the true slope or the remaining audit results.
                    updated = dict(task, name='revised', train=rows((*TRAIN, EXTRA)))
                    revision = run(key=key, task=updated)
                    old = run(key=key, name='sensor', train=task['train'], points=list(FRESH))
                    new = run(key=key, name='revised', train=updated['train'], points=list(FRESH))
                    if old['revision'] != revision['revision'] or new['revision'] != revision['revision']:
                        raise ValueError('Recheck did not compare the same library version')
                    trials.append(dict(family=family, slope=slope, offset=offset, expected=list(map(value, AUDIT)),
                                       **proposal, selected=scores['selected'], baseline=scores['baseline'],
                                       extra=updated['train'][-1], update=revision, before=old['selected'],
                                       after=new['selected'], freshExpected=list(map(value, FRESH))))
    groups = []
    for name in FAMILIES:
        group = [t for t in trials if t['family'] == name]
        groups.append(dict(name=name, tasks=len(group), accepted=sum(t['status'] == 'stored' for t in group),
                           exact=sum(t['selected'] == t['expected'] for t in group),
                           baselineExact=sum(t['baseline'] == t['expected'] for t in group)))
    followup = dict(extra=EXTRA, inputs=list(FRESH),
                    before=sum(t['before'] == t['freshExpected'] for t in trials),
                    after=sum(t['after'] == t['freshExpected'] for t in trials),
                    regressed=sum(t['before'] == t['freshExpected'] != t['after'] for t in trials),
                    reused=sum(t['update']['parent'] == 'sensor' for t in trials))
    return dict(total=len(trials), rows=groups, inputs=list(AUDIT), trials=trials, followup=followup)


def report(packet, path):
    source = (HERE / 'library-report.chaos').read_text(encoding='utf-8')
    return save_html(Framework.evaluate(source, {'input': packet}), path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html', help='Also export the measured data to a new offline HTML file')
    args = parser.parse_args()
    if args.html:
        destination = html_destination(args.html)
    data = dict(**restarts(), audit=audit())
    if args.html:
        report(data, destination)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
