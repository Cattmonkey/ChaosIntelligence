"""The callable contract and composition share one execution protocol."""
import unittest
from unittest.mock import patch

from chaos.language import Evaluator, LanguageError, Native, TailCall, check_type
from chaos.multiple_values import components


class CallableStateTests(unittest.TestCase):
    def test_callable_contract_and_multiple_results_through_agent(self):
        calls = []

        def respond(name, config, value):
            calls.append((name, value))
            return value + 1

        result = Evaluator(agent_handler=respond).run('''
            agent Add {}
            class Step { fn __call__(self,x){return_values(x+1,99)} }
            fn via(f:Function, x){f(x)}
            let chain = compose(fn(x){return_values(x,7)}, compose(Add,Step()))
            multiple_value_list(fn(){via(chain,40)})
        ''')
        self.assertEqual(calls, [('Add', 41)])
        self.assertEqual(result, [42, 7])

    def test_only_function_contract_probes_callable_protocol(self):
        with patch('chaos.objects.callable_object', return_value=False) as probe:
            self.assertEqual(check_type(42, 'Int'), 42)
            self.assertTrue(check_type(42, 'Any', _probe=True))
            probe.assert_not_called()
            self.assertFalse(check_type(42, 'Function', _probe=True))
            probe.assert_called_once_with(42)

    def test_composition_does_not_start_lazy_stages(self):
        result = Evaluator().run('''
            var calls = 0
            async fn later(x){calls=calls+1; x}
            fn* stream(x){calls=calls+1; yield x}
            async fn* async_stream(x){calls=calls+1; yield x}
            fn inspect(v){[type_of(v), calls, v]}
            let a = compose(inspect,later)(42)
            let b = compose(inspect,stream)(43)
            let c = compose(inspect,async_stream)(44);
            [a[0], a[1], b[0], b[1], c[0], c[1],
             await a[2], next(b[2]).value, (await anext(c[2])).value, calls]
        ''')
        self.assertEqual(result, ['Task', 0, 'Generator', 0, 'AsyncGenerator', 0, 42, 43, 44, 3])

    def test_invalid_inner_contract_prevents_next_effect(self):
        for expr in ('"text"', 'later(42)', 'stream(42)'):
            effects = []
            ev = Evaluator(tool_handler=lambda *args: effects.append(args))
            with self.subTest(expr=expr), self.assertRaisesRegex(LanguageError, '类型契约要求 Int'):
                ev.run('''
                    async fn later(x){tool("start", x)}
                    fn* stream(x){yield tool("start", x)}
                    fn wrong()->Int{%s}
                    fn outer(x){tool("outer", null)}
                    compose(outer,wrong)()
                ''' % expr)
            self.assertEqual(effects, [])

    def test_api_and_tail_continuations_restore_dynamic_context_and_result_policy(self):
        for flavor, body in [('fn', 'x'), ('async fn', 'x'),
                             ('fn*', 'yield x'), ('async fn*', 'yield x')]:
            with self.subTest(flavor=flavor):
                ev = Evaluator()
                inner, final = ev.run('''
                    %s source(x){%s}
                    fn final(x){return_values(x+1,7)}
                    [source,final]
                ''' % (flavor, body))
                inner.capabilities = frozenset()
                inner.body._module_scope = 'inner'
                span = {'line': 3, 'column': 1}
                observed = []

                def probe(value):
                    runner = ev.suspension.current
                    observed.append((runner.capabilities, runner.module_scope,
                                     ev.handled_error, ev.error_context))
                    return 'ok'

                def start(x):
                    return TailCall(inner, [x], contracts=('String',),
                                    continuations=((Native('probe', probe, ev), span),),
                                    module_scope='outer', handled_error='caught', error_context='ctx')

                entry = Native('start', start, ev, capabilities=frozenset({'read'}))
                length = Native('length', len, ev)
                for primary_only in (False, True):
                    result = ev.invoke(entry, [42], contracts=('Int',), all_results=True,
                                       continuations=((length, span), (final, span)),
                                       primary_only=primary_only)
                    self.assertEqual(components(result, ev), (3,) if primary_only else (3, 7))
                    self.assertIsNone(ev.handled_error)
                    self.assertIsNone(ev.error_context)
                self.assertEqual(observed, [(frozenset({'read'}), 'outer', 'caught', 'ctx')] * 2)
