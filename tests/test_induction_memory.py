"""Check the function library against real project memory and the probe runtime."""
from pathlib import Path
import tempfile
import unittest

from chaos import Framework, RunFailed, Settings
from chaos.program_values import cases_hash


CAPS = ['memory.read', 'memory.compare_exchange']
SOURCE = '''
import "std/induction" as I;
import "std/memory" as M;
let task = {name:"sensor",train:[{input:0,expect:1},{input:1,expect:4}],
            holdout:[{input:-1,expect:-2}]};
fn linear(c) { I.affine(c.train) }
if input.op == "audit" {
  var failures = {};
  for key in input.keys {
    let outcome = try { await I.recall(key,"sensor"); "accepted" } catch error { error.code };
    failures = set(failures,key,outcome)
  };
  failures
} else if input.op == "recall" {
  let saved = await I.recall(input.key,"sensor");
  if saved.status == "missing" { saved } else { [saved.revision,saved.call(5)] }
} else if input.op == "conflict" {
  // A trusted worker advances the same cell after the initial read.
  fn rival(c) {
    M.compare_exchange(input.key,0,{owner:c.id});
    [["abs"]]
  }
  await I.learn(input.key,[task],{linear:linear,rival:rival})
} else if input.op == "batch" {
  let bad = merge(task,{name:"bad",holdout:[{input:-1,expect:2}]});
  await I.learn(input.key,[set(task,"name","new"),bad],{linear:linear})
} else {
  let tasks = if input.op == "duplicate" { [task,task] } else { [task] };
  await I.learn(input.key,tasks,{linear:linear})
}
'''


def run(app, op, key='book', project='p'):
    return app.start(project, 1, dict(op=op, key=key), mode='source').result(45)


class InductionMemoryTests(unittest.TestCase):
    def test_stale_batch_never_overwrites_a_competing_commit(self):
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=SOURCE, capabilities=CAPS)
            result = run(app, 'conflict')
            self.assertEqual(result['tasks'][0]['winner'], ['linear'])
            self.assertEqual((result['status'], result['revision']), ('conflict', 1))
            self.assertEqual(app._store.memory_read('p', 'book'), dict(
                key='book', exists=True, revision=1, value={'owner': 'rival'}))

    def test_missing_and_denied_operations_leave_no_cell(self):
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=SOURCE, capabilities=['memory.read'])
            app.create_project('denied', source=SOURCE, capabilities=['memory.compare_exchange'])
            self.assertEqual(run(app, 'recall'), dict(status='missing', revision=0, name='sensor'))
            with self.assertRaisesRegex(RunFailed, 'memory.compare_exchange'):
                run(app, 'learn')
            with self.assertRaisesRegex(RunFailed, 'memory.read'):
                run(app, 'recall', project='denied')
            for project in ('p', 'denied'):
                self.assertFalse(app._store.memory_read(project, 'book')['exists'])

    def test_duplicate_names_and_late_rejection_do_not_partially_publish(self):
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=SOURCE, capabilities=CAPS)
            with self.assertRaises(RunFailed):
                run(app, 'duplicate')
            self.assertFalse(app._store.memory_read('p', 'book')['exists'])
            self.assertEqual(run(app, 'learn')['status'], 'stored')
            before = app._store.memory_read('p', 'book')
            with self.assertRaises(RunFailed):
                run(app, 'learn')
            result = run(app, 'batch')
            self.assertEqual((result['status'], result['revision']), ('rejected', 1))
            self.assertEqual([t['winner'] for t in result['tasks']], [['linear'], None])
            self.assertEqual(app._store.memory_read('p', 'book'), before)

    def test_reopen_revalidates_data_definition_examples_and_actual_behavior(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'library.sqlite3'
            with Framework(db, settings=Settings(':memory:')) as app:
                app.create_project('p', source=SOURCE, capabilities=CAPS)
                self.assertEqual(run(app, 'learn')['revision'], 1)
                book = app._store.memory_get('p', 'book')
                entry, = book['entries']
                task = entry['task']
                wrong = dict(task, holdout=[dict(input=-1, expect=2)])
                # A matching cases digest alone must not replace execution.
                bad_proof = dict(entry, task=wrong, casesHash=cases_hash(wrong['train'] + wrong['holdout']))
                broken_link = dict(entry, task=dict(task, name='other'), parent='absent')
                variants = {
                    'schema': dict(book, schema=True),
                    'duplicate': dict(book, entries=[entry, entry]),
                    'unrelated': dict(book, entries=[entry, broken_link]),
                }
                for key, modified in {
                    'unknown-field': dict(entry, source='0'),
                    'self-parent': dict(entry, parent='sensor'),
                    'same-author': dict(entry, authors=['w', 'w']),
                    'bad-operation': dict(entry, suffix=[['mul', True]]),
                    'equivalent-source': dict(entry, suffix=entry['suffix'] + [['add', 0]]),
                    'wrong-digest': dict(entry, casesHash='0' * 64),
                    'overlap': dict(entry, task=dict(task, holdout=task['train'][:1])),
                    'failed-replay': bad_proof,
                }.items():
                    variants[key] = dict(book, entries=[modified])
                for key, value in variants.items():
                    app._store.memory_put('p', key, value)

            with Framework(db, settings=Settings(':memory:')) as app:
                self.assertEqual(run(app, 'recall'), [1, 16])
                audit = dict(op='audit', keys=list(variants))
                failures = app.start('p', 1, audit, mode='source').result(45)
                for key, value in variants.items():
                    with self.subTest(key=key):
                        self.assertEqual(failures[key], 'user_throw')
                        self.assertEqual(app._store.memory_read('p', key), dict(
                            key=key, exists=True, revision=1, value=value))
