"""Learning is explicit and never repeats the effects that produced a sample."""
import json
from pathlib import Path
import tempfile
import unittest

from chaos import Evaluator, Framework, LanguageError, Settings, compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from tests.test_process_integration import definition, wait_for

ROOT = Path(__file__).resolve().parents[1]
IMPORT = 'import "std/replay" as R;'
MODEL = IMPORT + '''
import "std/neural" as N;
import "std/reinforce" as Q;
let q = Q.create([N.dense([[0,0]], [0])], rate=0.25, sync=2, stateWidth=1);
'''


def evidence(run, turn, *, revision=0, done=False):
    key = [run, revision, turn]
    action = dict(drive=1, grip=0)
    return dict(status='observed', id=key, before=[turn-1],
                decision=dict(action=action, blocked=[], proposal=dict(drive=4, grip=1)),
                receipt=dict(id=key, executed=action, observation=[turn], reward=1, done=done))


def run(source, value=None):
    return Evaluator().run(IMPORT + source, {'input': value})


def record(m, e, actions=None):
    actions = ([] if e['receipt']['done'] else [[1]]) if actions is None else actions
    return run('R.record(input.m, input.e, input.actions)', dict(m=m, e=e, actions=actions))


def event(run, turn):
    return dict(id=[run, 0, turn], executed=[1], state=[turn-1], nextState=[turn],
                reward=1, terminal=False, nextActions=[[1]])


class ReplayTests(unittest.TestCase):
    def test_reserves_per_run_slots_and_pages_in_explicit_order_across_json(self):
        m = run('R.create(["fast","slow"],["drive"],capacity=2)')
        self.assertEqual(run('R.draw(input, 1)', m), dict(samples=[], nextOffset=0))
        f1 = record(m, evidence('fast', 1))
        f2 = record(f1, evidence('fast', 2))
        both = record(f2, evidence('slow', 1))
        f3 = record(both, evidence('fast', 3))
        self.assertEqual(m['lanes'], {'fast': [], 'slow': []})
        self.assertEqual(f3['lanes']['fast'], [event('fast', 2), event('fast', 3)])
        restored = json.loads(json.dumps(f3, sort_keys=True))
        restored['lanes'] = dict(reversed(list(restored['lanes'].items())))
        batch = run('R.draw(input,2)', restored)
        self.assertEqual(batch, dict(samples=[event('fast', 3), event('slow', 1)], nextOffset=2))
        page = run('R.draw(input, 16, offset=2)', restored)
        self.assertEqual(page['samples'], [event('fast', 2)])
        self.assertEqual(page['nextOffset'], 0)
        self.assertEqual(record(f3, evidence('fast', 2)), f3)
        with self.assertRaises(LanguageError):
            record(f3, evidence('fast', 1))

    def test_rejects_gaps_revision_rollback_conflicts_and_continuation_after_terminal(self):
        m = run('R.create(["a"],["drive"],capacity=2)')
        e = evidence('a', 4, revision=2)
        a = record(m, e)
        closed = record(a, evidence('a', 5, revision=3, done=True))
        self.assertEqual(record(closed, e), closed)
        for row in [evidence('b', 5), evidence('a', 6, revision=3), evidence('a', 5, revision=1),
                    dict(evidence('a', 5, revision=2), before=[9]), evidence('a', 4, revision=3),
                    dict(e, receipt=dict(e['receipt'], reward=-99))]:
            with self.subTest(row=row), self.assertRaises(LanguageError):
                record(a, row)
        with self.assertRaises(LanguageError):
            record(a, e, [[-1]])
        with self.assertRaises(LanguageError):
            record(closed, evidence('a', 6, revision=3))

    def test_sample_preserves_channel_order_and_requires_real_receipt_and_next_mask(self):
        m = run('R.create(["a"],["grip","drive"])')
        e = evidence('a', 1)
        good = record(m, e, [[0, 1], [1, 0]])
        t = good['lanes']['a'][0]
        self.assertEqual(t['executed'], [0, 1])
        self.assertEqual(t['nextActions'], [[0, 1], [1, 0]])
        for bad in [dict(e, status='blocked'), dict(e, receipt=dict(e['receipt'], id=['a',0,2])),
                    dict(e, receipt=dict(e['receipt'], executed=e['decision']['proposal'])),
                    dict(e, receipt={'status': 'sent'}), evidence('a', 1, done=True)]:
            with self.subTest(bad=bad), self.assertRaises(LanguageError):
                record(m, bad, [[0,1]])
        for mask in [[], [[0]], [0, 1], [[0,True]], [[0,1]] * 17]:
            with self.subTest(mask=mask), self.assertRaises(LanguageError):
                record(m, e, mask)

    def test_invalid_configuration_and_corrupt_snapshot_fail_closed(self):
        for source in ['R.create([],["x"])', 'R.create(["a","a"],["x"])',
                       'R.create(["a"],["x","x"])', 'R.create(["a","b"],["x"],capacity=9)',
                       'R.create(["a"],[],capacity=0)', 'R.create([" "],["x"])']:
            with self.subTest(source=source), self.assertRaises(LanguageError):
                run(source)
        m = record(run('R.create(["a","b"],["drive"],capacity=2)'), evidence('a', 1))
        a = m['lanes']['a'][0]
        for bad in [dict(m, authority=True), dict(m, order=['a']), dict(m, capacity=True),
                    dict(m, channels=['g','x']), dict(m, lanes=dict(a=[a], b=[a])),
                    dict(m, lanes=dict(a=[a,a], b=[])), dict(m, lanes=dict(a=[a,event('a',3)], b=[])),
                    dict(m, lanes=dict(a=[dict(a, state=[False])], b=[]))]:
            with self.subTest(bad=bad), self.assertRaises(LanguageError):
                run('R.draw(input,1)', bad)
        for arguments in ('0', '17', '1,offset=-1', '1,offset=1'):
            with self.assertRaises(LanguageError):
                run('R.draw(input,' + arguments + ')', m)

    def test_strict_batch_fold_and_checkpoint_resume(self):
        a = event('a', 1)
        b = dict(event('b', 1), terminal=True, nextActions=[], reward=-1)
        result = Evaluator().run(MODEL + '''
          let once = R.fit(q, [input[0]]);
          let twice = R.fit(once.learner, [input[1]]);
          [q, twice, R.fit(q, input)]
        ''', {'input': [a, b]})
        old, twice, batch = result
        self.assertEqual(old['steps'], 0)
        self.assertEqual(twice['learner'], batch['learner'])
        self.assertEqual([u['id'] for u in batch['updates']], [a['id'], b['id']])
        self.assertEqual([u['synced'] for u in batch['updates']], [False, True])
        self.assertEqual([u['target'] for u in batch['updates']], [1, -1])
        self.assertEqual(batch['learner']['target'], batch['learner']['online'])
        self.assertEqual(Evaluator().run(MODEL + 'R.fit(q,input).learner.steps', {'input':[a,a]}), 2)
        for xs in [[], [a]*17, [a, dict(a, reward=2)], [dict(a, terminal=True)],
                   [dict(a, id=['a',0,True])], [dict(a, executed=[True])],
                   [dict(a, nextState=[])], [dict(a, state=[float('inf')])], [dict(a, extra=1)]]:
            with self.subTest(test=xs[:2]), self.assertRaises(LanguageError):
                Evaluator().run(MODEL + 'R.fit(q, input)', {'input':xs})

    def test_old_target_and_successor_action_mask_come_from_recorded_data(self):
        t = dict(event('a', 1), nextActions=[[0],[-2]])
        out = Evaluator().run(IMPORT + '''
          import "std/neural" as N; import "std/reinforce" as Q;
          let q = Q.create([N.dense([[0,1]], [0])], rate=0.5, gamma=0.5, sync=1);
          R.fit(q,[input])
        ''', {'input': t})
        self.assertEqual(out['updates'][0]['target'], 1)
        self.assertEqual(out['updates'][0]['error'], 0)

    def test_effects_are_not_replayed_on_process_restart(self):
        program = MODEL + '''
          async fn step(ctx) {
            if ctx.turn == 1 {
              let m = R.record(R.create(["rig"], ["drive"]), ctx.state);
              process_step({memory:m, learner:q}, "stored")
            } else {
              let page = R.draw(ctx.state.memory, 1);
              let result = R.fit(ctx.state.learner, page.samples);
              process_step(result.learner, result.updates, true)
            }
          }
          export {step};
        '''
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'replay.sqlite3'
            with Framework(db, settings=Settings(':memory:')) as app:
                app.create_project('p', source='0', files={'dot.chaos': program},
                                   capabilities=['process.manage'])
                app.create_process('p', 1, 'dot', definition(), state=evidence('rig', 1, done=True))
                first = wait_for(app, timeout=12)
                self.assertEqual(first['status'], 'waiting')
                self.assertEqual(first['state']['learner']['steps'], 0)
            with Framework(db, settings=Settings(':memory:')) as app:
                app.send_process('p', 'dot', 'train', message_id='train1')
                end = wait_for(app, predicate=lambda p:p['turn'] == 2, timeout=12)
                self.assertEqual(end['status'], 'completed')
                self.assertEqual(end['output'][0]['id'], ['rig',0,1])
                self.assertEqual(end['state']['steps'], 1)
                app.send_process('p', 'dot', 'train', message_id='train1')
                self.assertEqual(app.get_process('p', 'dot')['turn'], 2)

    def test_same_observation_conflicting_goals_require_explicit_context(self):
        source = (ROOT / 'examples/feedback/specialize.chaos').read_text()
        self.assertEqual(analyze(source)['diagnostics'], [])
        expected = dict(initial=[1,0], single=[0,1], split=[1,1], replaceAll=False,
                        adoptSplit=True, audit=[1,-1,None])
        for program in (source, load_executable(compile_executable(source))):
            self.assertEqual(Evaluator().run(program), expected)

    def test_routing_declines_ties_and_unknown_goals_but_chooses_a_unique_maximum(self):
        result = Evaluator().run(MODEL + """
          let policy = {a:q, b:Q.create([N.dense([[0,1]], [0])])};
          let actions = [[1],[-1]];
          [Q.route(policy, null, [1], actions), Q.route(policy, "other", [1], actions),
           Q.route(policy, "a", [1], actions), Q.route(policy, "b", [1], [[1],[1.0]]),
           Q.route(policy, "b", [1], actions), Q.choose(q,[1],actions).index]
        """)
        self.assertEqual(result, [None, None, None, None,
                                  dict(context='b', index=0, values=[1,-1], action=[1]), 0])

    def test_reviewed_checkpoint_survives_reopen_and_stale_writer_cannot_replace_it(self):
        # An older snapshot must not overwrite a reviewed and committed learner.
        program = MODEL + """
          import "std/heredity" as H;
          import "std/memory" as M;
          let cell = M.read("policy");
          if cell.exists { cell } else {
            let batch = R.fit(q, [input]);
            fn score(c) {
              map(fn(x) { -abs(x - Q.value(c.policy, [0], [1])) }, c.cases)
            }
            let result = await H.review(q, batch.learner, [1], score);
            if result.accepted {
              let saved = M.compare_exchange("policy", cell.revision, result.state);
              let stale = M.compare_exchange("policy", cell.revision, q);
              [saved.swapped, stale.swapped, stale.revision]
            } else { null }
          }
        """
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'policy.sqlite3'
            with Framework(db, settings=Settings(':memory:')) as app:
                app.create_project('p', source=program,
                                   capabilities=['memory.read', 'memory.compare_exchange'])
                saved = app.start('p', 1, event('a', 1), mode='source').result(12)
                self.assertEqual(saved, [True, False, 1])
            with Framework(db, settings=Settings(':memory:')) as app:
                restored = app.start('p', 1, None, mode='source').result(12)
                self.assertEqual(restored['revision'], 1)
                self.assertEqual(restored['value']['steps'], 1)
                self.assertEqual(restored['value']['online'][0]['weights'], [[0, 0.25]])

    def test_compiled_controller_consolidates_or_rejects_without_overwriting_current(self):
        src = (ROOT / 'examples/feedback/consolidate.chaos').read_text()
        self.assertEqual(analyze(src)['diagnostics'], [])
        labels = {c['label'] for c in analyze(IMPORT + ' R.')['completions']}
        self.assertTrue({'create','draw','fit','record'} <= labels)
        for program in [src, format_source(src), load_executable(compile_executable(src))]:
            for x in (0, 1):
                report = Evaluator().run(program, {'input':x})
                self.assertEqual(report['requested'], 3)
                self.assertEqual(report['trainedOn'], [1])
                self.assertEqual(report['accepted'], x == 0)
                self.assertEqual(report['regressed'], [0] if x else [])
                self.assertEqual(report['candidateSteps'], 1)
                self.assertEqual(report['retainedSteps'], 0 if x else 1)
                if x:
                    self.assertGreater(sum(report['after']), sum(report['before']))


if __name__ == '__main__':
    unittest.main()
