"""The editor checks a Function contract without invoking the candidate."""
import unittest
from unittest.mock import patch

from chaos.ide_language import analyze
from chaos.language import Evaluator, LanguageError


USE = 'fn use(f:Function){f(42)};'
STATIC = 'let method=staticmethod(fn(a){a});'


class CallableAnalysis(unittest.TestCase):
    def test_static_method_crosses_bindings_and_call_sites(self):
        for body in (
            'use(method)',
            'use(f=method)',
            'let alias:Function=method;use(alias)',
            'var f:Function=method;f=method;use(f)',
            'fn defaulted(f:Function=method){f(42)};defaulted()',
            'class C{var f:Function=method};let c=C();C.f=method;c.f=method;use(c.f)',
            'let scope=prompt_scope(prompt_tag(),handler=method);42',
            'import "std/iter" as I;collect(I.map(method,[42]))[0]',
        ):
            with self.subTest(body=body):
                source = USE + STATIC + body
                self.assertEqual(analyze(source)['diagnostics'], [])
                self.assertEqual(Evaluator().run(source), 42)

    def test_function_contract_matches_runtime_for_known_values(self):
        for declaration, expected in (
            (STATIC, True),
            ('let method=staticmethod(staticmethod(fn(a){a}));', True),
            ('let method=classmethod(fn(cls,a){a});', False),
            ('let method=property(fn(a){a});', False),
            ('let method=42;', False),
            ('let method={__call__:fn(a){a}};', False),
            ('class Empty{};let method=Empty();', False),
            ('class Empty{};let method=Empty();method.__call__=fn(a){a};', False),
            ('class C{let __call__=42};let method=C();', False),
            ('class C{let __call__=property()};let method=C();', False),
            ('class C{let __call__=property(fn(self){fn(x){x}})};let method=C();', True),
            ('class C{let __call__=classmethod(fn(cls,x){x})};let method=C();', True),
            ('class C{fn __call__(self,x){x}};class D(C){};let method:Instance=D();', True),
            ('class C{};let method=C;', True),
            ('let method=length;', True),
            ('agent method {provider:"local",tools:[]};', True),
        ):
            with self.subTest(declaration=declaration):
                self.assertIs(Evaluator().run(declaration+'contract_accepts("Function",method)'), expected)
                for use in ('use(method)', 'let f:Function=method'):
                    source = USE + declaration + use
                    diagnostics = analyze(source)['diagnostics']
                    self.assertEqual([d['code'] for d in diagnostics], [] if expected else ['type_mismatch'])
                    if diagnostics:
                        item = diagnostics[0]
                        self.assertEqual(source[item['from']:item['to']], 'method')

    def test_unknown_protocols_and_class_updates_stay_conservative(self):
        for body in (
            'fn invoke(f:Descriptor){use(f)};invoke(method)',
            'class C{fn __call__(self,x){x}};fn invoke(f:Instance){use(f)};invoke(C())',
            'class C{};class D(C){};let x=D();let alias=C;alias.__call__=method;use(x)',
            'class C{};let x=C();setattr(C,"__call__",method);use(x)',
        ):
            with self.subTest(body=body):
                source = USE + STATIC + body
                self.assertEqual(analyze(source)['diagnostics'], [])
                self.assertEqual(Evaluator().run(source), 42)

    def test_inline_arguments_and_write_contracts_are_checked(self):
        for source in (
            USE + 'use(property())',
            USE + 'class C{};use(C())',
            'let method=property();var f:Function=length;f=method',
            'class C{var __call__:Function=length};C.__call__=42',
        ):
            with self.subTest(source=source):
                self.assertEqual([d['code'] for d in analyze(source)['diagnostics']], ['type_mismatch'])
                with self.assertRaises(LanguageError):
                    Evaluator().run(source)

    def test_analysis_does_not_run_hooks_or_callbacks(self):
        source = USE + '''
        class DescriptorSlot {fn __get__(self,obj,owner){tool("unreachable",0)}}
        class Worker {let __call__=DescriptorSlot()}
        let worker:Function=Worker();
        use(worker);
        use(staticmethod(fn(a){tool("unreachable",a)}))
        '''
        with patch.object(Evaluator, '_s_invoke', side_effect=AssertionError('executed user code')):
            self.assertEqual(analyze(source)['diagnostics'], [])
