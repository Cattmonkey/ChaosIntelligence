"""Reconstruct common operations from real, append-only induction libraries."""
from pathlib import Path
import unittest

from chaos import Framework, RunFailed, Settings, compile_executable
from chaos.ide_language import analyze, format_source

ROOT = Path(__file__).resolve().parents[1]
DEMO = (ROOT / 'examples/feedback/abstract.chaos').read_text(encoding='utf-8')
SOURCE = '''
import "std/induction" as I;
if input != null {
  async fn worker(c) { input.recipe }
  await I.learn("tasks",[input.task],{single:worker})
} else {
  let view=await I.discover("tasks");
  if view.status == "found" {
    let points=[-20,-1,0,3,10,50];
    let rewritten=map(fn(name){map(view.functions[name],points)},view.names);
    {status:view.status,steps:view.steps,checked:view.checked,before:view.before,after:view.after,
     saved:view.saved,count:view.occurrences,tasks:view.tasks,outputs:rewritten,
     source:program_info(view.program).files["main.chaos"],shared:map(view.call,points)}
  } else { view }
}
'''
POINTS = [-20, -1, 0, 3, 10, 50]
ABS = ['abs']


def apply(recipe, x):
    for op in recipe:
        if op[0] == 'abs':
            x = abs(x)
        elif op[0] == 'add':
            x += op[1]
        elif op[0] == 'upper':
            x = min(x, op[1])
        elif op[0] == 'mul':
            x *= op[1]
        else:
            raise ValueError(op)
    return x


def predictions(recipe):
    return [apply(recipe, x) for x in POINTS]


class AbstractionTests(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('study', source=SOURCE, capabilities=['memory.read', 'memory.compare_exchange'])
        self.recipes = []

    def run_source(self, data=None):
        return self.app.start('study', 1, data, mode='source').result(30)

    def add(self, name, steps):
        rows = [dict(input=x, expect=apply(steps, x)) for x in (-2, 1, 5)]
        task = dict(name=name, train=rows[:2], holdout=rows[2:])
        result = self.run_source(dict(task=task, recipe=steps))
        self.assertEqual(result['status'], 'stored')
        self.recipes.append(steps)

    def view(self):
        cell = self.app._store.memory_read('study', 'tasks')
        result = self.run_source()
        self.assertEqual(cell, self.app._store.memory_read('study', 'tasks'))
        if result['status'] == 'found':
            self.assertEqual(result['outputs'], list(map(predictions, self.recipes)))
            self.assertEqual(result['shared'], predictions(result['steps']))
            self.assertEqual(result['checked'], len(self.recipes) * 3)
            self.assertEqual(result['saved'], result['before'] - result['after'])
        return result

    def test_no_write_no_benefit_and_no_inflation_by_existing_sharing(self):
        self.assertEqual(self.view(), dict(status='unchanged', revision=0, before=0, after=0, saved=0))
        first = [['add', 3], ABS, ['mul', 2]]
        self.add('first', first)
        self.add('alias', first)
        self.add('child', first + [['upper', 8]])
        self.add('second', [['add', 1], ABS, ['mul', 2]])
        self.assertEqual(self.view(), dict(status='unchanged', revision=4, before=8, after=8, saved=0))
        self.add('third', [['add', 2], ABS, ['mul', 2]])
        result = self.view()
        self.assertEqual(result['steps'], [ABS, ['mul', 2]])
        self.assertEqual(result['tasks'], ['first', 'second', 'third'])
        self.assertEqual((result['before'], result['after']), (11, 10))
        self.assertIn('let f1 = f0;', result['source'])
        # The existing library breaks ties by name, so "alias" precedes "first".
        self.assertIn('min([f1(x), 8])', result['source'])

    def test_nonoverlap_and_cross_task_support(self):
        self.add('a', [ABS] * 6)
        self.assertEqual(self.view()['status'], 'unchanged')
        self.add('b', [['add', 3], ABS, ABS, ['mul', 2]])
        result = self.view()
        self.assertEqual((result['steps'], result['count'], result['saved']), ([ABS, ABS], 4, 2))
        self.assertIn('shared(shared(shared(x)))', result['source'])

    def test_middle_segments_are_compiled_with_their_context_and_inert_names(self):
        common = [ABS, ['mul', 3], ['upper', 20]]
        name = 'left/"); tool("other", 0)'
        self.add(name, [['add', -4]] + common + [['add', 1]])
        self.add('right', [['add', 2]] + common + [['mul', 2]])
        result = self.view()
        self.assertEqual(result['steps'], common)
        self.assertEqual(result['tasks'], [name, 'right'])
        self.assertNotIn('other', result['source'])
        self.assertEqual((result['before'], result['after']), (10, 9))

    def test_replay_refuses_corrupt_evidence_before_mining(self):
        self.add('a', [['add', 1], ABS])
        book = self.app._store.memory_get('study', 'tasks')
        book['entries'][0]['casesHash'] = 'wrong'
        self.app._store.memory_put('study', 'tasks', book)
        with self.assertRaises(RunFailed):
            self.run_source()
        self.assertEqual(self.app._store.memory_get('study', 'tasks'), book)

    def test_compiled_example_uses_same_library_after_extension(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        image = compile_executable(format_source(DEMO))
        self.app.create_project('demo', source=DEMO, capabilities=['memory.read', 'memory.compare_exchange'])

        def invoke(data):
            return self.app.start_executable('demo', 1, image, data).result(30)
        self.assertEqual(invoke('recall')['status'], 'unchanged')
        self.assertEqual(invoke(None)['checked'], 15)
        self.assertEqual(invoke('extend')['status'], 'stored')
        self.assertEqual(invoke(-8)['value'], 17)
        after = invoke('recall')
        self.assertEqual((after['checked'], after['revision'], after['saved']), (20, 2, 5))
        self.assertEqual(after['left'], [5, 5, 15])
