"""Online search receives one outcome per revision, never the held-out readings."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from chaos import Framework, RunFailed, Settings


CAPS = ['memory.read', 'memory.compare_exchange']
SOURCE = '''
import "std/induction" as I;
await I.tune(input.key,input.expected,input.task,input.library,limit=input.limit)
'''
PRIOR = {'old-device': [['mul', 3], ['add', 1], ['abs']]}
TASK = dict(name='device-17', train=[dict(input=1, expect=4), dict(input=2, expect=7)],
            holdout=[dict(input=-2, expect=-5)])
MAGNITUDE = dict(TASK, holdout=[dict(input=-2, expect=5)])
HALF = dict(name='half', train=[dict(input=x, expect=x//2) for x in (0, 2, 4, 6)],
            holdout=[dict(input=8, expect=4)])


def request(expected=0, task=TASK, key='policy', library=PRIOR, limit=4):
    return dict(key=key, expected=expected, task=task, library=library, limit=limit)


def summary(result):
    return dict(mode=result['plan']['mode'], budget=result['plan']['budget'],
                tried=result['search']['tried'], outcome=result['outcome'])


class StrategyMemoryTests(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('p', source=SOURCE, capabilities=CAPS)
        self.store = self.app._store

    def tune(self, project='p', **options):
        handle = self.app.start(project, 1, request(**options), mode='source')
        result = handle.result(45)
        self.probes = [e['payload']['passed'] for e in handle.watch()
                       if e['type'] == 'program.probe.completed']
        return result

    def test_holdout_changes_only_feedback_and_never_triggers_a_retry(self):
        passed = self.tune(key='left', task=MAGNITUDE)
        self.assertEqual(self.probes, [True])
        rejected = self.tune(key='right')
        self.assertEqual(self.probes, [False])
        self.assertEqual(passed['plan'], rejected['plan'])
        self.assertEqual(passed['search'], rejected['search'])
        self.assertEqual(passed['plan']['mode'], 'inherit')
        self.assertEqual(passed['steps'], PRIOR['old-device'])
        self.assertIsNone(rejected['steps'])
        for key, result, outcome in [('left', passed, 'passed'), ('right', rejected, 'rejected')]:
            self.assertEqual((result['status'], result['revision'], result['outcome']),
                             ('recorded', 1, outcome))
            self.assertEqual(self.store.memory_get('p', key),
                             dict(schema=1, turn=1, limit=4, history=[summary(result)]))

    def test_stale_revision_skips_the_probe_and_the_write(self):
        self.tune()
        before = self.store.memory_read('p', 'policy')
        with patch.object(self.store, 'memory_compare_exchange', wraps=self.store.memory_compare_exchange) as cas:
            self.assertEqual(self.tune(expected=0), dict(status='conflict', revision=1))
            self.assertEqual(self.probes, [])
            cas.assert_not_called()
        self.assertEqual(self.store.memory_read('p', 'policy'), before)

    def test_concurrent_writer_wins_after_the_probe_without_replaying_it(self):
        exchange = self.store.memory_compare_exchange
        rival = dict(schema=1, turn=1, limit=4,
                     history=[dict(mode='fresh', budget=4, tried=1, outcome='passed')])

        def intervene(project_id, key, expected_revision, value):
            # Exercise the real database compare-and-exchange after another
            # transaction advances the revision between read and commit.
            self.store.memory_put(project_id, key, rival)
            return exchange(project_id, key, expected_revision, value)

        with patch.object(self.store, 'memory_compare_exchange', side_effect=intervene) as cas:
            self.assertEqual(self.tune(task=MAGNITUDE), dict(status='conflict', revision=1))
            cas.assert_called_once()
        self.assertEqual(self.probes, [True])
        self.assertEqual(self.store.memory_read('p', 'policy'),
                         dict(key='policy', exists=True, value=rival, revision=1))

    def test_state_contains_only_recent_summaries_and_is_scoped_to_project_and_key(self):
        records = []
        for i in range(8):
            result = self.tune(expected=i, task=dict(TASK if i%2 else MAGNITUDE, name='private-'+str(i)))
            self.assertEqual((result['status'], result['revision']), ('recorded', i+1))
            records.append(summary(result))
        state = self.store.memory_read('p', 'policy')
        self.assertEqual(state['value'], dict(schema=1, turn=8, limit=4, history=records[-6:]))
        self.app.create_project('another', source=SOURCE, capabilities=CAPS)
        for result in (self.tune(key='separate', library={}), self.tune(project='another', library={})):
            self.assertEqual((result['revision'], result['plan']['mode']), (1, 'fresh'))
        self.assertEqual(self.store.memory_read('p', 'policy'), state)

    def test_no_match_still_persists_feedback_without_a_probe(self):
        for limit, outcome in [(1, 'exhausted'), (12, 'unresolved')]:
            key = 'budget-' + str(limit)
            result = self.tune(key=key, task=HALF, library={}, limit=limit)
            self.assertEqual(self.probes, [])
            self.assertEqual((result['status'], result['outcome'], result['steps']),
                             ('recorded', outcome, None))
            self.assertEqual(self.store.memory_get('p', key),
                             dict(schema=1, turn=1, limit=limit, history=[summary(result)]))

    def test_cold_creation_and_missing_capabilities_cannot_change_memory(self):
        cold = SOURCE.replace("await I.tune", "let pending = I.tune") + "; type_of(pending)"
        self.app.create_project('idle', source=cold, capabilities=[])
        with patch.object(self.store, 'memory_read', wraps=self.store.memory_read) as read:
            self.assertEqual(self.tune(project='idle'), 'Task')
            self.assertFalse(self.probes)
            read.assert_not_called()
        for project, allowed, denied in [('reader', CAPS[:1], CAPS[1]), ('writer', CAPS[1:], CAPS[0])]:
            self.app.create_project(project, source=SOURCE, capabilities=allowed)
            with self.subTest(project=project), self.assertRaisesRegex(RunFailed, denied):
                self.tune(project=project)
            self.assertFalse(self.store.memory_read(project, 'policy')['exists'])

    def test_wrong_cell_limit_or_revision_type_cannot_overwrite_state(self):
        self.store.memory_put('p', 'functions', dict(schema=1, entries=[]))
        self.tune()
        for overrides in [dict(key='functions', expected=1), dict(expected=1, limit=3),
                          dict(expected=True), dict(expected=1.0)]:
            key = overrides.get('key', 'policy')
            before = self.store.memory_read('p', key)
            with self.subTest(options=overrides), self.assertRaises(RunFailed):
                self.tune(**overrides)
            self.assertEqual(self.store.memory_read('p', key), before)

    def test_cli_restart_resumes_the_previous_decision_and_rejects_stale_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'strategy.sqlite3'

            def invoke(expected, task=TASK):
                args = [sys.executable, '-B', '-m', 'chaos', 'run', '-c', SOURCE, '--config', ':memory:',
                        '--db', str(path), '--input-json', json.dumps(request(expected, task))]
                return json.loads(subprocess.check_output(args, timeout=60))

            first = invoke(0)
            self.assertEqual((first['plan']['mode'], first['outcome']), ('inherit', 'rejected'))
            self.assertEqual(invoke(0), dict(status='conflict', revision=1))
            next_task = dict(name='device-18', train=[dict(input=3, expect=10), dict(input=4, expect=13)],
                             holdout=[dict(input=-4, expect=-11)])
            second = invoke(1, next_task)
            self.assertEqual((second['plan']['mode'], second['outcome']), ('fresh', 'passed'))
            self.assertEqual(second['steps'], [['mul', 3], ['add', 1]])
            with Framework(path, settings=Settings(':memory:')) as app:
                cell = app._store.memory_read('workspace', 'policy')
                self.assertEqual(cell['revision'], 2)
                self.assertEqual(cell['value'], dict(schema=1, turn=2, limit=4,
                                                     history=[summary(first), summary(second)]))
