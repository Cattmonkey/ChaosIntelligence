"""Automatic search submits one finalist to the existing induction transaction."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from chaos import Framework, RunFailed, Settings
from chaos.runtime import Context


CAPS = ['memory.read', 'memory.compare_exchange']
SOURCE = '''
import "std/induction" as I;
if input.op == "recall" {
  let f = await I.recall(input.key,input.name);
  {revision:f.revision,parent:f.parent,outputs:map(f.call,[-7,-1,0,2,8]),
   source:program_info(f.program).files["main.chaos"]}
} else if input.op == "explicit" {
  fn line(c) { I.affine(c.train) }
  await I.learn(input.key,input.tasks,{manual:line})
} else {
  await I.learn(input.key,input.tasks)
}
'''


def samples(fn, points):
    return [dict(input=x, expect=fn(x)) for x in points]


def line(x):
    return 3*x + 1


def clipped(x):
    return min(abs(line(x)), 10)


LINE = dict(name='calibrate', train=samples(line, [0, 1, 2]), holdout=samples(line, [-2, 5]))
CLIPPED = dict(name='clipped', train=samples(clipped, [-2, 0, 1, 2, 6]), holdout=samples(clipped, [-6, 9]))


class SynthesisMemoryTests(unittest.TestCase):
    def setUp(self):
        app = Framework(settings=Settings(':memory:'))
        self.addCleanup(app.close)
        app.create_project('p', source=SOURCE, capabilities=CAPS)
        self.app = app
        forbidden = patch.object(Context, 'model_agent', side_effect=AssertionError('Unexpected model call'))
        self.addCleanup(forbidden.stop)
        forbidden.start()

    def learn(self, *tasks, key='book', op='auto'):
        payload = dict(tasks=list(tasks), op=op, key=key)
        handle = self.app.start('p', 1, payload, mode='source')
        result = handle.result(45)
        self.probes = [e['payload'] for e in handle.watch() if e['type'] == 'program.probe.completed']
        return result

    def test_different_holdouts_cannot_change_search_or_trigger_a_second_attempt(self):
        # Both the line and its absolute value fit the training data. Only the
        # negative holdout distinguishes them. The learner must not switch.
        good = self.learn(LINE)
        self.assertEqual((good['status'], good['revision']), ('stored', 1))
        self.assertEqual([(p['passed'], p['testCount']) for p in self.probes], [(True, 5)])
        bad = self.learn(dict(LINE, holdout=samples(lambda x: abs(line(x)), [-2, 5])), key='other')
        self.assertEqual((bad['status'], bad['revision']), ('rejected', 0))
        self.assertEqual([(p['passed'], p['testCount']) for p in self.probes], [(False, 5)])
        success, failure = good['tasks'][0], bad['tasks'][0]
        self.assertEqual(success['search'], failure['search'])
        self.assertEqual(success['search']['status'], 'matched')
        self.assertEqual(success['search']['steps'], [['mul', 3], ['add', 1]])
        self.assertEqual(len(success['attempts']), 1)
        attempt, = failure['attempts']
        self.assertTrue(attempt['training'])
        self.assertFalse(attempt['holdout'])
        self.assertEqual(attempt['counterexample'], dict(input=-2, expect=5, actual=-5))
        self.assertIsNone(failure['winner'])
        self.assertFalse(self.app._store.memory_read('p', 'other')['exists'])

    def test_failed_second_task_rolls_back_first_and_preserves_old_revision(self):
        written = self.learn(LINE, op='explicit')
        self.assertEqual(written['tasks'][0]['winner'], ['manual'])
        cell = self.app._store.memory_read('p', 'book')
        with self.assertRaises(RunFailed):
            self.learn(dict(CLIPPED, name=LINE['name']))
        self.assertEqual(self.app._store.memory_read('p', 'book'), cell)
        first = dict(LINE, name='second')
        last = dict(LINE, name='third', holdout=[dict(input=9, expect=-1)])
        result = self.learn(first, last)
        self.assertEqual((result['status'], result['revision']), ('rejected', 1))
        self.assertEqual([t['search']['status'] for t in result['tasks']], ['matched', 'matched'])
        self.assertIsNotNone(result['tasks'][0]['winner'])
        self.assertIsNone(result['tasks'][1]['winner'])
        self.assertEqual(self.app._store.memory_read('p', 'book'), cell)

    def test_unsolved_training_has_no_final_probe_or_memory_write(self):
        task = dict(name='half', train=samples(lambda x: x // 2, [0, 2, 4, 6]),
                    holdout=[dict(input=8, expect=4)])
        result = self.learn(task)
        self.assertEqual((result['status'], result['revision']), ('rejected', 0))
        report, = result['tasks']
        self.assertEqual(report['attempts'], [])
        search = report['search']
        self.assertIn(search['status'], ('unresolved', 'exhausted'))
        self.assertIsNone(search['steps'])
        self.assertGreater(search['tried'], 0)
        self.assertEqual(self.probes, [])
        self.assertFalse(self.app._store.memory_read('p', 'book')['exists'])

    def test_explicit_workers_do_not_fall_back_to_synthesis(self):
        rejected = self.learn(CLIPPED, op='explicit')
        self.assertEqual(rejected['status'], 'rejected')
        report, = rejected['tasks']
        self.assertIsNone(report.get('search'))
        attempt, = report['attempts']
        self.assertEqual(attempt['authors'], ['manual'])
        self.assertFalse(attempt['training'])
        self.assertFalse(self.app._store.memory_read('p', 'book')['exists'])

    def test_new_process_inherits_existing_function_and_stores_only_the_suffix(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'book.sqlite3'

            def run(op, **args):
                command = [sys.executable, '-B', '-m', 'chaos', 'run', '-c', SOURCE,
                           '--db', str(path), '--config', ':memory:', '--input-json',
                           json.dumps(dict(op=op, key='book', **args))]
                return json.loads(subprocess.check_output(command, timeout=60))

            seed = run('explicit', tasks=[LINE])
            self.assertEqual((seed['status'], seed['revision']), ('stored', 1))
            result = run('auto', tasks=[CLIPPED])
            self.assertEqual((result['status'], result['revision']), ('stored', 2))
            task, = result['tasks']
            self.assertEqual(task['parent'], 'calibrate')
            self.assertIn('calibrate', task['search']['parents'])
            self.assertEqual(task['search']['steps'], [['mul', 3], ['add', 1], ['abs'], ['upper', 10]])
            saved = run('recall', name='clipped')
            self.assertEqual((saved['revision'], saved['parent']), (2, 'calibrate'))
            self.assertEqual(saved['outputs'], [clipped(x) for x in [-7, -1, 0, 2, 8]])
            self.assertIn('abs(f0(x))', saved['source'])
            with Framework(path, settings=Settings(':memory:')) as reopened:
                book = reopened._store.memory_get('workspace', 'book')
                self.assertEqual(book['schema'], 1)
                parent, child = book['entries']
                self.assertEqual(parent['task'], LINE)
                self.assertEqual(child['suffix'], [['abs'], ['upper', 10]])
                self.assertEqual(set(child), {'authors', 'casesHash', 'definitionHash', 'parent', 'suffix', 'task'})
