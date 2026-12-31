"""A learned team survives process restart and optimistic writes without replay."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, Final, Framework, ProviderSpec, Registry, RunFailed, Settings
from chaos.modules import ProgramBundle
from examples.feedback.architecture_study import EXAMS, TASKS, TRAIN
from tests.test_architecture_agents import IMPORT, PROTOTYPE, answer, target
from tests.test_plasticity_runtime import CAPS
from tests.test_process_integration import definition, wait_for


AGENTS = IMPORT + PROTOTYPE + '''
    agent examine { provider:"fixture.exam", tools:[] }
    agent measure { provider:"fixture.meter", tools:[] }
'''
PROCESS = AGENTS + '''
    let step = A.controller(examine,workers=base,measure=measure);
    export {step};
'''
REVISE = AGENTS + '''
    await A.revise("team",input.revision,input.event,examine,initial=input.initial,
                   workers=base,measure=measure)
'''


def samples(name, points):
    return [dict(x=list(p), y=target(name, p)) for p in points]


def task(name):
    return dict(name=name, train=samples(name, TRAIN))


def request(i, born=5):
    return dict(cooperate=dict(name='e', born=born, x=[4, i]))


class DurableArchitecture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        program = ProgramBundle(IMPORT + '''
            fn check(name) { input.exam }
            await A.step(input.state,input.task,check)
        ''')
        state = Evaluator().run(IMPORT + 'A.create(2)')
        for name in TASKS:
            data = dict(state=state, task=task(name), exam=samples(name, EXAMS[name]))
            lesson = Evaluator().run(program, {'input': data})
            if not lesson['accepted']:
                raise AssertionError((name, lesson['reason']))
            state = lesson['state']
            if name == 'd':
                cls.prefix = state
        cls.learned = state

    def setUp(self):
        self.calls = []
        self.registry = Registry()
        for name in ('fixture.math', 'fixture.exam', 'fixture.meter'):
            self.registry.register_provider(ProviderSpec(name, self.provider))

    def provider(self, req, context):
        self.calls.append((req.name, req.input))
        if req.name == 'examine':
            return Final(samples(req.input, EXAMS[req.input]))
        if req.name == 'measure':
            return Final(target(req.input['name'], req.input['x']))
        return Final(answer(req.input))

    def check_effects(self, i, *, fused=False):
        names = [name for name, _ in self.calls]
        if fused:
            self.assertEqual(names, ['arch_team5', 'measure'])
            self.assertEqual(self.calls[0][1]['args'], [4, i])
        else:
            self.assertCountEqual(names[:2], ['arch_op1', 'arch_op3'])
            self.assertEqual(names[2:], ['arch_op5', 'measure'])
            self.assertEqual(self.calls[2][1]['args'], [16, max(0, i)])
        self.assertEqual(self.calls[-1][1], request(i)['cooperate'])
        self.calls.clear()

    def test_queued_third_hit_fuses_only_the_next_request_and_survives_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'actors.db'

            def connect():
                return Framework(path, registry=self.registry, settings=Settings(':memory:'))

            def read(turn):
                row = wait_for(app, predicate=lambda r: r['turn'] == turn or
                               r['status'] == 'needs_reconciliation', timeout=45)
                self.assertEqual(row['status'], 'waiting', app.get_run(row['lastRunId']).get('error'))
                self.assertNotIn('state', row['output'])
                return row

            def hit(turn, i, queued=False):
                if not queued:
                    app.send_process('p', 'dot', request(i), message_id=str(turn))
                row = read(turn)
                output = row['output']
                count = turn - 3
                self.assertEqual((output['turn'], output['events']), (6, count))
                self.assertEqual(output['credited'], ['a', 'd', 'e'])
                self.assertEqual(output['prediction'], target('e', [4, i]))
                self.assertEqual(output['route']['waves'], [['e']] if count > 3 else [['a', 'd'], ['e']])
                bank = row['state']['bank']
                self.assertEqual([n['transfers'] for n in bank['nodes']], [count, 0, 0, count, 0, 0])
                self.assertEqual(bank['nodes'][4]['hits'], count)
                self.assertEqual(row['state']['policy'], self.learned['policy'])
                self.check_effects(i, fused=count > 3)
                return row['state']

            with connect() as app:
                app.create_project('p', source='throw "unexpected bootstrap"', files={'dot.chaos': PROCESS},
                                   capabilities=['process.manage'])
                app.create_process('p', 1, 'dot', definition(), state=self.prefix)
                self.assertEqual(read(1)['output']['reason'], 'waiting')
                self.assertFalse(self.calls)
                for turn, name in enumerate(('e', 'f'), 2):
                    app.send_process('p', 'dot', dict(task=task(name)), message_id=str(turn))
                    row = read(turn)
                    self.assertTrue(row['output']['accepted'])
                self.assertEqual(row['state'], self.learned)
                self.assertEqual(self.calls, [('examine', 'e'), ('examine', 'f')])
                self.calls.clear()
                hit(4, 4)
                hit(5, -5)
                app._engine.pause_dispatch(True)
                app.send_process('p', 'dot', request(6), message_id='6')
            with connect() as app:
                checkpoint = hit(6, 6, queued=True)
                receipt = app.send_process('p', 'dot', request(6), message_id='6')
                self.assertEqual(receipt['status'], 'consumed')
            with connect() as app:
                self.assertEqual(read(6)['state'], checkpoint)
                self.assertFalse(self.calls)
                hit(7, -7)

    def test_lost_compare_exchange_never_replays_operators_or_measurement(self):
        with Framework(settings=Settings(':memory:'), registry=self.registry) as app:
            app.create_project('p', source=REVISE, capabilities=CAPS)
            store = app._store

            def submit(revision, event, initial=None):
                data = dict(revision=revision, event=event, initial=initial)
                return app.start('p', 1, data, mode='source').result(45)

            first = submit(0, request(4), self.learned)
            self.assertEqual((first['status'], first['revision']), ('stored', 1))
            self.assertEqual(first['state']['bank']['events'], 1)
            self.check_effects(4)
            winner = Evaluator().run(
                IMPORT + 'A.assess(input,{name:"f",born:6,x:[4,5],y:29}).state',
                {'input': first['state']},
            )
            exchange = store.memory_compare_exchange

            def race(project, key, revision, candidate):
                self.assertEqual(candidate['bank']['nodes'][4]['hits'], 2)
                store.memory_put(project, key, winner)
                return exchange(project, key, revision, candidate)

            with patch.object(store, 'memory_compare_exchange', side_effect=race) as save:
                conflict = dict(status='conflict', revision=2)
                self.assertEqual(submit(1, request(5)), conflict)
                self.check_effects(5)
                self.assertEqual(submit(1, request(5)), conflict)
                self.assertEqual(submit(1, dict(task=task('a'))), conflict)
                save.assert_called_once()
            self.assertFalse(self.calls)
            self.assertEqual(store.memory_get('p', 'team'), winner)
            # A stale binding and a repeated coordinate cannot trigger a new measurement.
            for invalid in (request(6, born=4), request(4.0)):
                with self.subTest(event=invalid), self.assertRaises(RunFailed):
                    submit(2, invalid)
            self.assertFalse(self.calls)
            self.assertEqual(store.memory_read('p', 'team')['revision'], 2)
            retained = submit(2, None)
            self.assertEqual((retained['status'], retained['revision'], retained['state']),
                             ('retained', 2, winner))
            recovered = submit(2, request(5))
            self.assertEqual((recovered['status'], recovered['revision']), ('stored', 3))
            self.assertEqual([n['hits'] for n in recovered['state']['bank']['nodes']], [0, 0, 0, 0, 2, 1])
            self.check_effects(5)
