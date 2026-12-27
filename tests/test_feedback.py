"""Feedback transitions share one step contract across streams and live Processes."""
import threading
import time
import unittest

from chaos import Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, Settings
from chaos.language import Native
from chaos.suspension import TERMINAL
from tests.test_process_integration import definition, wait_for


IMPORT = 'import "std/feedback" as F;\n'


class FeedbackTests(unittest.TestCase):
    def evaluate(self, source, **options):
        return Evaluator(**options).run(IMPORT + source)

    def test_cold_construction_one_pull_and_early_close(self):
        result = self.evaluate('''
          var events = [];
          async fn sense(c) { events = append(events, "sense"); process_step(c.state + 1, c.turn) }
          async fn policy(x) { events = append(events, "policy"); x + 1 }
          async fn advance(c) {
            events = append(events, "advance");
            process_step(c.state + c.action, c.observation)
          }
          let step = F.controller(sense, policy, advance);
          let pending = F.run(step, 0, 8);
          let stream = F.frames(step, 0, 8);
          let pull = anext(stream);
          let before = [events, type_of(pending), type_of(stream), type_of(pull)];
          let first = await pull;
          await aclose(stream);
          [before, first.value, events]
        ''')
        self.assertEqual(result, [
            [[], 'Task', 'AsyncGenerator', 'Task'],
            {'state': 3, 'output': 1, 'done': False},
            ['sense', 'policy', 'advance'],
        ])

    def test_zero_turns_validate_but_never_invoke(self):
        self.assertEqual(self.evaluate('''
          fn fail(c) { throw "called" }
          [await F.run(fail, 17, 0), await acollect(F.frames(fail, 17, 0))]
        '''), [{'state': 17, 'output': None, 'done': False}, []])
        for args in ('42, 0, 0', 'f, f, 0', 'f, 0, -1', 'f, 0, true',
                     'f, 0, 0, offset = -1', 'f, 0, 0, offset = false'):
            with self.subTest(args=args), self.assertRaises(LanguageError):
                self.evaluate('fn f(c) { process_step(0) }; await F.run(' + args + ')')

    def test_resume_by_offset_matches_uninterrupted_run_and_yields_terminal_once(self):
        prefix, tail, full = self.evaluate('''
          fn step(c) { process_step(c.state + c.turn, c.turn, c.turn == 4) }
          let prefix = await F.run(step, 0, 2);
          let tail = await acollect(F.frames(step, prefix.state, 10, offset = prefix.output));
          [prefix, tail, await F.run(step, 0, 10)]
        ''')
        self.assertEqual(prefix, {'state': 3, 'output': 2, 'done': False})
        self.assertEqual(tail, [
            {'state': 6, 'output': 3, 'done': False},
            {'state': 10, 'output': 4, 'done': True},
        ])
        self.assertEqual(tail[-1], full)

    def test_terminal_observation_skips_both_policy_and_advance(self):
        self.assertEqual(self.evaluate('''
          fn sense(c) { process_step(c.state + 1, "stopped", true) }
          fn never(c) { throw "unexpected callback" }
          await acollect(F.frames(F.controller(sense, never, never), 6, 10))
        '''), [{'state': 7, 'output': 'stopped', 'done': True}])

    def test_invalid_context_or_callback_never_enters_sensor(self):
        for ctx in ('{state:1}', '{turn:1}', '{state:1,turn:true}', '{state:1,turn:0}',
                    '{state:1,turn:1.5}', '{state:bad,turn:1}'):
            with self.subTest(ctx=ctx):
                result = self.evaluate('''
                  var calls = 0;
                  fn bad(c) { calls = calls + 1; process_step(0, null, true) }
                  let rejected = try { await F.controller(bad, bad, bad)(''' + ctx + '''); false }
                                 catch e { true };
                  [rejected, calls]
                ''')
                self.assertEqual(result, [True, 0])
        for callbacks in ('0,f,f', 'f,0,f', 'f,f,0'):
            with self.subTest(callbacks=callbacks), self.assertRaises(LanguageError):
                self.evaluate('fn f(c) { c }; F.controller(' + callbacks + ')')

    def test_step_requires_exact_shape_boolean_and_plain_json(self):
        cases = ('null', '{state:0,output:0}', '{state:0,out:0,done:true}',
                 '{state:0,output:0,done:true,extra:false}', '{state:0,output:0,done:1}',
                 '{state:[fn(x){x}],output:0,done:false}', '{state:0,output:complex(1),done:false}')
        for value in cases:
            with self.subTest(value=value), self.assertRaises(LanguageError):
                self.evaluate('fn step(c){' + value + '}; await F.run(step, 0, 1)')

    def test_reject_invalid_intermediate_results_before_next_callback(self):
        for callbacks, expected in (('bad,sink,sink', 0), ('ok,bad,sink', 1), ('ok,policy,bad', 2)):
            with self.subTest(callbacks=callbacks):
                self.assertEqual(self.evaluate('''
                  var count = 0;
                  fn ok(c) { count = count + 1; process_step(0, 1) }
                  fn policy(x) { count = count + 1; x }
                  fn bad(x) { {state:0, output:fn(y){y}, done:false} }
                  fn sink(c) { count = 100; process_step(0) }
                  let step = F.controller(''' + callbacks + ''');
                  let failed = try { await F.run(step, 0, 1); false } catch e { true };
                  [failed, count]
                '''), [True, expected])

    def test_policy_and_stream_consumer_cannot_mutate_retained_state(self):
        ev = Evaluator()

        def mutate(frame):
            frame['state']['n'] = 99
            frame['done'] = True

        def policy(view):
            view['n'] = 88
            return view

        result = ev.run(IMPORT + '''
          fn sense(c) { process_step(c.state, c.state) }
          fn advance(c) { process_step({n:c.state.n + 1}, [c.observation.n, c.action.n]) }
          let initial = {n:0};
          let stream = F.frames(F.controller(sense, policy, advance), initial, 2);
          mutate((await anext(stream)).value);
          [initial, await acollect(stream)]
        ''', {'mutate': Native('mutate', mutate, ev), 'policy': Native('policy', policy, ev)})
        self.assertEqual(result, [{'n': 0}, [{'state': {'n': 2}, 'output': [1, 88], 'done': False}]])

    def test_agent_can_implement_step_directly_with_the_full_turn_context(self):
        seen = []

        def agent(name, config, ctx):
            seen.append(ctx)
            return {'state': ctx['state'] + 1, 'output': ctx['turn'], 'done': ctx['turn'] == 2}

        value = self.evaluate('agent step { tools:[] }; await F.run(step, 40, 8)', agent_handler=agent)
        self.assertEqual(value, {'state': 42, 'output': 2, 'done': True})
        self.assertEqual(seen, [{'state': 40, 'turn': 1}, {'state': 41, 'turn': 2}])

    def test_nested_task_never_runs(self):
        for callback in ('outer', 'F.controller(ok,outer,ok)'):
            with self.subTest(callback=callback):
                self.assertEqual(self.evaluate('''
                  var calls = 0;
                  async fn inner() { calls = calls + 1; process_step(0) }
                  async fn outer(c) { inner() }
                  fn ok(c) { process_step(0) }
                  let rejected = try { await F.run(''' + callback + ''', 0, 1); false } catch e { true };
                  [rejected, calls]
                '''), [True, 0])

    def test_refuses_borrowed_task_without_cancelling_it(self):
        self.assertEqual(self.evaluate('''
          var released = false;
          async fn outside() { while !released { await sleep(0.001) }; 42 }
          let external = spawn(outside());
          fn borrow(c) { external }
          fn ok(c) { process_step(0) }
          let direct = try { await F.run(borrow, 0, 1) } catch e { e.code };
          let policy = try { await F.run(F.controller(ok, borrow, ok), 0, 1) } catch e { e.code };
          released = true;
          [direct, policy, task_info(external).cancellationRequested, await external]
        '''), ['task_group_error', 'task_group_error', False, 42])

    def test_policy_error_propagates_after_cleanup_without_advancing(self):
        ev = Evaluator()
        value = ev.run(IMPORT + '''
          var events = [];
          async fn policy(x) {
            try { await sleep(0.001); throw "policy failed" }
            finally { events = append(events, "drained") }
          }
          fn unexpected(c) { events = append(events, "advance"); process_step(1) }
          let step = F.controller(fn(c){process_step(c.state, c.turn)}, policy, unexpected);
          let failure = try { await F.run(step, 42, 5) } catch e { e.value };
          [failure, events]
        ''')
        self.assertEqual(value, ['policy failed', ['drained']])
        self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_cancel_waits_for_effect_and_closes_groups_before_caller_continues(self):
        for operation in ('step({state:0, turn:1})', 'anext(F.frames(step, 0, 5))', 'F.run(step, 0, 5)'):
            with self.subTest(operation=operation):
                entered, drained = threading.Event(), threading.Event()
                cancellations = []

                def effect(kind, payload, cancel):
                    entered.set()
                    cancellations.append(cancel.wait(2))
                    time.sleep(0.02)
                    drained.set()
                    return 1

                ev = Evaluator(tool_handler=lambda *args: None, effect_handler=effect)

                # Check while the caller is live, before global evaluator teardown.
                def observed():
                    return drained.is_set() and all(g.state == 'closed' for g in ev.suspension.groups)

                result = ev.run(IMPORT + '''
                  async fn policy(x) { tool("test.block", x) }
                  fn never(c) { throw "advance after cancellation" }
                  let step = F.controller(fn(c){process_step(c.state, c.turn)}, policy, never);
                  let operation = spawn(''' + operation + ''');
                  while !started() { await sleep(0.001) };
                  cancel(operation);
                  while task_info(operation).state != "cancelled" { await sleep(0.001) };
                  observed()
                ''', {'started': Native('started', entered.is_set, ev), 'observed': Native('observed', observed, ev)})
                self.assertTrue(result)
                self.assertEqual(cancellations, [True])
                self.assertTrue(all(t.state in TERMINAL for t in ev.suspension.tasks))

    def test_exported_controller_runs_real_process_and_policy_receives_only_observation(self):
        seen = []

        def decide(request, context):
            seen.append(request.input)
            return Final(request.input + 1)

        registry = Registry()
        registry.register_provider(ProviderSpec('local.policy', decide))
        source = IMPORT + '''
          agent policy { provider:"local.policy", tools:[] }
          async fn sense(c) { process_step(c.state + 1, if c.turn == 1 { 2 } else { c.input }) }
          fn advance(c) { process_step(c.state + c.action, [c.turn, c.observation], c.turn == 2) }
          let step = F.controller(sense, policy, advance);
          export {step};
        '''
        with Framework(':memory:', settings=Settings(':memory:'), registry=registry) as app:
            app.create_project('p', source='throw "unexpected main"', files={'dot.chaos': source},
                               capabilities=['process.manage'])
            app.create_process('p', 1, 'dot', definition(), state=42)
            first = wait_for(app)
            self.assertEqual((first['state'], first['output'], first['status']), (46, [1, 2], 'waiting'))
            app.send_process('p', 'dot', 7)
            last = wait_for(app, predicate=lambda p: p['turn'] == 2)
            self.assertEqual((last['state'], last['output'], last['status']), (55, [2, 7], 'completed'))
            self.assertEqual(seen, [2, 7])


if __name__ == '__main__':
    unittest.main()
