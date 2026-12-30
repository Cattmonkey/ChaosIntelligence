"""Verified expression compilation, collective search, evidence and re-use."""
from pathlib import Path
import unittest
from unittest.mock import patch

from chaos import Final, Framework, LanguageError, ProviderSpec, Registry, RunFailed, Settings, compile_executable
from chaos.ide_language import analyze, format_source
from chaos.runtime import Context


PREFIX = 'import "std/induction" as I;'
DEMO = (Path(__file__).resolve().parents[1] / 'examples/feedback/library.chaos').read_text(encoding='utf-8')
CAPS = ['memory.read', 'memory.compare_exchange']


class InductionTests(unittest.TestCase):
    def app(self, source, registry=None):
        app = Framework(settings=Settings(':memory:'), registry=registry)
        self.addCleanup(app.close)
        app.create_project('p', source=source, capabilities=CAPS)
        return app

    def test_pure_compilation_generates_ordinary_integer_functions(self):
        source = PREFIX + '''
            let steps=I.affine([{input:-4,expect:6},{input:2,expect:-6}]);
            let recipe=steps+[["abs"],["upper",7]];
            let f=I.compile(recipe);
            [steps,type_of(f),map(f,[-6,-1,0,3]),module_from(I.program(recipe),{input:0}).learned(2)]
        '''
        self.assertEqual(Framework.evaluate(source), [[['mul', -2], ['add', -2]], 'Function', [7, 0, 2, 7], 6])
        for value in ([], [['add', True]], [['mul', 2.0]], [['abs', 0]], [['upper', 1001]],
                      [['add', '0); tool("x",1)']], [['abs']] * 7, [['other', 1]], ['abs']):
            with self.subTest(value=value), self.assertRaises(LanguageError):
                Framework.evaluate(PREFIX + 'I.compile(input)(0)', {'input': value})
        with self.assertRaises(LanguageError):
            Framework.evaluate(PREFIX + 'I.compile([["abs"]])(false)')

    def test_input_validation_before_proposals_and_cold_creation(self):
        source = PREFIX + '''
            var calls=0;
            fn worker(c) { calls=calls+1; [["add",1]] }
            let a={input:1,expect:2};
            let b={input:0,expect:1};
            let t={name:"test",train:[a,b],holdout:[{input:2,expect:3}]};
            let unused=I.learn("key",[t],{w:worker});
            let bad=[set(t,"holdout",[]), set(t,"holdout",[b]), set(t,"train",[a,a]),
                     set(t,"train",[a,set(b,"input",false)]), set(t,"name"," "),set(t,"entry","x")];
            var rejected=0;
            for task in bad {
              try { await I.learn("key",[set(t,"name","first"),task],{w:worker}) } catch e { rejected=rejected+1 }
            };
            [calls,rejected]
        '''
        app = self.app(source)
        self.assertEqual(app.start('p', 1, None, mode='source').result(15), [0, 6])
        self.assertFalse(app._store.memory_read('p', 'key')['exists'])

    def test_concurrent_workers_and_deterministic_deduplication(self):
        source = PREFIX + '''
            let ch=channel();
            async fn first(c) { await channel_receive(ch); [["mul",2]] }
            async fn second(c) { await channel_send(ch,1); [["mul",2]] }
            let t={name:"double",train:[{input:0,expect:0},{input:1,expect:2}],holdout:[{input:-1,expect:-2}]};
            let result=await I.learn("d",[t],{z:second,a:first});
            let saved=await I.recall("d","double");
            [result.tasks[0].winner,length(result.tasks[0].attempts),map(saved.call,[-1,2]),await saved.program(7)]
        '''
        app = self.app(source)
        self.assertEqual(app.start('p', 1, None, mode='source').result(15), [['a'], 2, [-2, 4], 14])

    def test_agent_interface_never_receives_holdout_and_bad_data_cannot_be_source(self):
        received = []
        registry = Registry()

        def worker(request, context):
            received.append(request.input)
            return Final([['mul', 2], ['add', -1]])

        registry.register_provider(ProviderSpec('fixture.designer', worker))
        source = PREFIX + '''
            agent designer {provider:"fixture.designer", tools:[]}
            let task={name:input,train:[{input:1,expect:1},{input:2,expect:3}],holdout:[{input:10,expect:19}]};
            await I.learn("library",[task],{custom:designer});
            let saved=await I.recall("library",input);
            [saved.name,saved.call(7),program_info(saved.program).files["main.chaos"]]
        '''
        app = self.app(source, registry)
        name = 'bad-name); tool("anything",42)'
        result = app.start('p', 1, name, mode='source').result(15)
        self.assertEqual(received, [dict(id='custom', train=[dict(input=1, expect=1),
                                                             dict(input=2, expect=3)], library={})])
        self.assertEqual(result[:2], [name, 13])
        self.assertNotIn(name, result[2])

    def test_ide_compilation_and_reusing_a_verified_prefix_without_model_calls(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        self.assertEqual({c['label'] for c in analyze(PREFIX + ' I.')['completions']},
                         {'affine', 'compile', 'program', 'learn', 'recall', 'explore', 'discover', 'synthesize',
                          'priors', 'assess', 'practice', 'tune', 'validate'})
        signature = analyze(PREFIX + ' I.learn(')['signatureHelp']
        self.assertEqual([p['name'] for p in signature['parameters']], ['key', 'tasks', 'workers', 'policy'])
        image = compile_executable(format_source(DEMO))
        app = self.app(DEMO)
        with patch.object(Context, 'model_agent', side_effect=AssertionError('Unexpected model call')):
            first = app.start_executable('p', 1, image).result(30)
            self.assertEqual(first['status'], 'stored')
            second = first['tasks'][1]
            self.assertEqual(second['winner'], ['linear', 'absolute'])
            self.assertEqual(second['parent'], 'calibrate')
            self.assertEqual(second['attempts'][1]['counterexample'], dict(input=-2, expect=5, actual=-5))
            self.assertEqual(second['attempts'][-1]['cost'], 2)
            stored = app._store.memory_get('p', 'sensor.library.v1')['entries']
            self.assertEqual(stored[1]['suffix'], [['abs']])
            self.assertEqual(stored[0]['suffix'], [['mul', 3], ['add', 1]])
            self.assertNotIn('program', stored[1])
            replay = app.start('p', 1, -3, mode='source').result(15)
            self.assertEqual(replay['value'], 8)
            self.assertIn('abs(f0(x))', replay['source'])

    def test_model_opt_in_uses_only_data_and_no_tools(self):
        app = self.app(DEMO)
        with patch.object(Context, 'model_agent', autospec=True, return_value='[["abs"]]') as model:
            result = app.start('p', 1, {'useModel': True}, mode='source').result(30)
            self.assertEqual(result['tasks'][1]['winner'], ['linear', 'model'])
            self.assertEqual(model.call_count, 2)
            for call in model.call_args_list:
                _, config, brief, allowed, _ = call.args
                self.assertEqual(config['route'], 'function-induction')
                self.assertFalse(allowed)
                self.assertEqual(set(brief), {'id', 'train', 'library'})
            self.assertEqual(model.call_args_list[1].args[2]['library'], {'calibrate': [['mul', 3], ['add', 1]]})
        app = self.app(DEMO)
        with patch.object(Context, 'model_agent', return_value='[["add", "malformed"]]'):
            with self.assertRaises(RunFailed):
                app.start('p', 1, {'useModel': True}, mode='source').result(15)
        self.assertFalse(app._store.memory_read('p', 'sensor.library.v1')['exists'])
