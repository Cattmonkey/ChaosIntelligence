"""Fleet is ordinary Chaos. No live machines, remote models or screen input."""
from pathlib import Path
import threading
import time
import unittest

from chaos import Evaluator, Framework, LanguageError, Registry, Settings, compile_executable
from chaos.computer_adapters import ComputerSpec
from chaos.ide_language import analyze
from test_registered_computers import Driver


IMPORT = 'import "std/fleet" as F;\n'
EXAMPLE = (Path(__file__).resolve().parents[1] / 'examples/computer-fleet.chaos').read_text()


class FleetTests(unittest.TestCase):
    def host(self, names=('alpha', 'beta'), *, shared=False, driver=Driver):
        calls, opened = [], []
        def factory(context):
            context.checkpoint()
            item = driver(calls)
            opened.append(item)
            return item
        registry = Registry()
        for name in names:
            registry.register_computer(ComputerSpec(name, factory,
                resource_id='shared' if shared else 'fixture:' + name))
        app = Framework(registry=registry, settings=Settings(':memory:'))
        self.addCleanup(app.close)
        return app, calls, opened

    def start(self, app, src, value=None, *, grant=True, mode='source'):
        project = app.create_project('fleet', source=src,
                                     capabilities=['computer.control'] if grant else ['browser.control'])
        if mode == 'compiled':
            return app.start_executable('fleet', project['version'], compile_executable(src), value)
        return app.start('fleet', project['version'], value, mode=mode)

    def test_cold_example_and_preflight_before_first_effect(self):
        self.assertEqual(analyze(EXAMPLE)['diagnostics'], [])
        self.assertEqual(Evaluator().run(EXAMPLE, {'input': None}), 'Task')
        for args in ('{}, w, v', '{a:1,b:2,c:3,d:4,e:5}, w, v',
                     '{alpha:1,"bad binding":2}, w, v', '{alpha:[{live:w}]}, w, v',
                     '{alpha:1}, 0, v', '{alpha:1}, w, 2', '{alpha:1}, w, v, stream=1'):
            with self.subTest(args=args):
                calls = []
                ev = Evaluator(computer_handler=lambda *a: calls.append(a))
                with self.assertRaises(LanguageError):
                    ev.run(IMPORT + 'fn w(c,x){x} fn v(x,y){true} await F.run(' + args + ')')
                self.assertEqual(calls, [])

    def test_actual_parallel_observation_order_evidence_and_progress(self):
        for mode in ('source', 'graph', 'compiled'):
            with self.subTest(mode=mode):
                barrier = threading.Barrier(2)
                class Parallel(Driver):
                    def call(self, command, checkpoint):
                        checkpoint()
                        barrier.wait(5)
                        return super().call(command, checkpoint)
                app, calls, opened = self.host(driver=Parallel)
                jobs = {'beta': {'expectedTitle': 'Fixture device'}, 'alpha': {'expectedTitle': 'different'}}
                run = self.start(app, EXAMPLE, jobs, mode=mode)
                reports = run.result(12)
                self.assertEqual(list(reports), list(jobs))
                self.assertEqual([v['accepted'] for v in reports.values()], [True, False])
                self.assertEqual([item.close_count for item in opened], [1, 1])
                self.assertEqual([op for op, _ in calls], ['driver', 'driver', 'close', 'close'])
                evidence = {r['data']['binding']:r['id'] for r in app.computer_history('fleet')['items']
                            if r['kind'] == 'observation'}
                self.assertEqual({k:v['result']['observationId'] for k,v in reports.items()}, evidence)
                events = app.events('fleet', run_id=run.id, limit=300)['items']
                stages = [e['payload']['data'] for e in events if e['type'] == 'bot.progress']
                self.assertEqual(stages, [{'binding':'beta', 'stage':'attached'},
                                          {'binding':'alpha', 'stage':'attached'},
                                          {'binding':'beta', 'stage':'accepted'},
                                          {'binding':'alpha', 'stage':'rejected'}])

    def test_four_leases_and_async_verification_after_release(self):
        app, calls, opened = self.host(('a','b','c','d'))
        src = IMPORT + '''
          var held = [];
          fn work(c, x) { held=append(held,c); x*2 }
          async fn check(x, y) {
            await sleep(0);
            x*2 == y && length(filter(fn(c){computer_info(c).status=="closed"}, held)) == 4
          }
          await F.run({a:1,b:2,c:3,d:4}, work, check)
        '''
        run = self.start(app, src)
        self.assertEqual(run.result(8), {k:{'accepted':True,'result':2*i}
                                        for i,k in enumerate('abcd',1)})
        self.assertEqual([item.close_count for item in opened], [1]*4)
        self.assertFalse(any(e['type']=='bot.progress' for e in app.events('fleet')['items']))

    def test_authority_or_attach_failure_does_not_dispatch_any_worker(self):
        for grant, shared, second, count in ((False,False,'beta',0), (True,True,'beta',1),
                                               (True,False,'missing',1)):
            with self.subTest(grant=grant, shared=shared, second=second):
                app, calls, opened = self.host(shared=shared)
                run = self.start(app, EXAMPLE, {'alpha':{}, second:{}}, grant=grant)
                self.assertEqual(run.wait(8)['status'], 'failed')
                self.assertEqual([item.close_count for item in opened], [1]*count)
                self.assertEqual([op for op, _ in calls], ['close']*count)
                self.assertEqual(app._engine.device_leases, {})

    def test_live_results_nested_tasks_and_non_boolean_checks_are_errors(self):
        for worker, verify in (('fn work(c,x){{resource:c}}', 'true'),
                               ('async fn work(c,x){computer_observe(c,false)}', 'true'),
                               ('fn work(c,x){x}', '1'), ('fn work(c,x){x}', '"ok"')):
            with self.subTest(worker=worker, verify=verify):
                app, calls, opened = self.host()
                src = IMPORT + worker + '; await F.run({alpha:1},work,fn(x,y){' + verify + '})'
                self.assertEqual(self.start(app, src).wait(8)['status'], 'failed')
                self.assertEqual([item.close_count for item in opened], [1])
                self.assertEqual([op for op, _ in calls], ['close'])

    def test_work_failure_closes_every_target_before_control_returns(self):
        both_started = threading.Barrier(2)
        cancelled = threading.Event()
        class InFlight(Driver):
            def call(self, command, checkpoint):
                both_started.wait(5)
                if self is opened[1]:
                    # Stay in the driver until the failing sibling cancels us.
                    deadline = time.monotonic() + 5
                    while time.monotonic() < deadline:
                        try:
                            checkpoint()
                        except BaseException:
                            cancelled.set()
                            raise
                        time.sleep(0.005)
                    raise AssertionError('Driver did not receive cancellation')
                return super().call(command, checkpoint)
        app, calls, opened = self.host(driver=InFlight)
        src = IMPORT + '''
          async fn work(c, job) {
            await computer_observe(c, false);
            if job == 0 { throw "failed" } else { await sleep(0); job }
          }
          try { await F.run({alpha:0, beta:1}, work, fn(x,y){true}) }
          catch e { e.value }
        '''
        self.assertEqual(self.start(app, src).result(12), 'failed')
        self.assertTrue(cancelled.is_set())
        self.assertEqual([item.close_count for item in opened], [1, 1])
        self.assertEqual(app._engine.device_leases, {})
        records = app.computer_history('fleet')['items']
        self.assertFalse(any(r['data'].get('automatic') for r in records))
        self.assertEqual(sum(r['kind']=='observation' for r in records), 2)

    def test_cancelling_group_does_not_cancel_a_borrowed_observation(self):
        started, release = threading.Event(), threading.Event()
        class Borrowed(Driver):
            def call(self, command, checkpoint):
                if self is opened[0]:
                    started.set()
                    if not release.wait(5):
                        raise AssertionError('Borrowed operation drained as a group member')
                elif not self.sequence:
                    if not started.wait(5):
                        raise AssertionError('Borrower never started')
                else:
                    release.set()
                return super().call(command, checkpoint)
        app, calls, opened = self.host(driver=Borrowed)
        src = '''
          async with await computer_attach("alpha") as first {
            async with await computer_attach("beta") as second {
              let borrowed = computer_observe(first, false);
              async fn wait_for_it() { await borrowed }
              async fn fail() { await computer_observe(second, false); throw "sibling" }
              let error = try {
                async with task_group() as workers {
                  workers.spawn(wait_for_it());
                  workers.spawn(fail());
                }
              } catch e { e.value };
              await computer_observe(second, false);
              [error, observation_info(await borrowed).binding, task_info(borrowed).cancellationRequested]
            }
          }
        '''
        self.assertEqual(self.start(app, src).result(12), ['sibling', 'alpha', False])
        self.assertEqual([item.close_count for item in opened], [1, 1])
