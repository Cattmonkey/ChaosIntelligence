"""Independent outer-update reference and strict task boundaries."""
import unittest

from chaos import Evaluator, LanguageError
from chaos.ide_language import analyze


IMPORT = 'import "std/neural" as N;'
START = IMPORT + '''
let m = [N.dense([[0]], [0])];
let a = {x:[1],y:1};
let b = {x:[-1],y:-1};
'''


def evaluate(code, data=None):
    return Evaluator().run(START + code, {'input': data})


class MetaLearningTests(unittest.TestCase):
    def test_tasks_have_equal_weight_independent_of_length_or_declaration_order(self):
        # x=0 trains only the bias. Two updates toward 1 give .75, three
        # toward -1 give -.875. Half an outer step takes 0 to -.03125.
        src = '''
          let result = N.reptile(m,input,rate=0.5,step=0.5);
          [result,m]
        '''
        a, b = [{'x':[0],'y':1}] * 2, [{'x':[0],'y':-1}] * 3
        result, initial = evaluate(src, {'z':b, 'a':a})
        self.assertEqual(evaluate(src, {'a':a, 'z':b}), [result, initial])
        self.assertEqual(initial[0]['bias'], [0])
        self.assertEqual(result['model'][0]['bias'], [-0.03125])
        self.assertEqual(result['tasks'], [dict(name='a', steps=2), dict(name='z', steps=3)])

    def test_adaptation_reuses_sgd_in_the_supplied_example_order(self):
        forward, backward, reference = evaluate('''
          let x = {x:[0],y:1};
          let y = {x:[0],y:0};
          [N.adapt(m,[x,y],rate=0.5), N.adapt(m,[y,x],rate=0.5),
           N.train(N.train(m,x.x,x.y,0.5).model,y.x,y.y,0.5).model]
        ''')
        self.assertEqual(forward, reference)
        self.assertEqual(forward[0]['bias'], [0.25])
        self.assertEqual(backward[0]['bias'], [0.5])

    def test_deep_hidden_coordinates_and_activation_preserved(self):
        layers = [
            dict(weights=[[0.5, -0.25], [1, 2]], bias=[0.25, -0.5], activation='softsign'),
            dict(weights=[[1, -0.5]], bias=[0.75], activation='linear'),
        ]
        tasks = {'one':[dict(x=[1,2], y=1),dict(x=[2,1], y=-1)],
                 'two':[dict(x=[0,1], y=0.3),dict(x=[1,0], y=1)]}
        env = dict(tasks=tasks, model=layers)
        actual = evaluate('N.reptile(input.model,input.tasks,rate=0.125,step=0.75).model', env)
        peers = [evaluate('N.adapt(input.model,input.samples,rate=0.125)',
                          dict(model=layers, samples=t)) for t in tasks.values()]
        for i, (base, trained) in enumerate(zip(layers, actual)):
            self.assertEqual(base['activation'], trained['activation'])
            def coords(layer):
                return layer['bias'] + sum(layer['weights'], [])
            vectors = [coords(peer[i]) for peer in peers]
            expected = [x + 0.75 * ((y-x) + (z-x)) / 2
                        for x, y, z in zip(coords(base), *vectors)]
            self.assertEqual(coords(trained), expected)

    def test_plasticity_freezes_parameters_without_cutting_the_gradient(self):
        original, hidden, readout, frozen, shared = evaluate('''
          let net = [N.dense([[2]],[0]),N.dense([[3]],[0])];
          let point = {x:[1],y:5};
          [net, N.train(net,[1],5,0.25,plasticity=[0.5,0]).model,
           N.adapt(net,[point],rate=0.25,plasticity=[0,1]),
           N.adapt(net,[point],rate=0.25,plasticity=[0,0]),
           N.reptile(net,{a:[point,point]},rate=0.125,step=0.5,plasticity=[0,1]).model]
        ''')
        self.assertEqual(hidden[0], dict(weights=[[1.625]],bias=[-0.375],activation='linear'))
        self.assertEqual(hidden[1], original[1])
        self.assertEqual(readout[0], original[0])
        self.assertEqual(readout[1], dict(weights=[[2.5]],bias=[-0.25],activation='linear'))
        self.assertEqual(frozen, original)
        self.assertEqual(shared[0], original[0])
        self.assertNotEqual(shared[1], original[1])

    def test_invalid_plasticity_is_never_coerced(self):
        for invalid in ([True], [-1], [1.5], [], [0,1], 0.5, 'all', [float('inf')]):
            with self.subTest(invalid=invalid), self.assertRaises(LanguageError):
                evaluate('N.adapt(m,[a],rate=0.1,plasticity=input)', invalid)

    def test_invalid_tasks_do_not_yield_an_initialization(self):
        for expr in ('N.adapt(m,[],rate=1)', 'N.adapt(m,[a],rate=0)',
                     'N.adapt(m,[{x:[1],y:true}],rate=0.1)',
                     'N.adapt(m,[{x:[1],y:0,extra:0}],rate=0.1)',
                     'N.reptile(m,{},rate=1,step=1)', 'N.reptile(m,{x:[a]},rate=1,step=1)',
                     'N.reptile(m,{x:[a,b]},rate=1,step=1.1)',
                     'N.reptile(m,{x:[a,b]},rate=1,step=0)',
                     'N.reptile(m,{x:[a,b]},rate=true,step=0.5)',
                     'N.reptile(m,{x:[a,b],z:[a,fn(x){x}]},rate=1,step=1)',
                     'N.reptile(m,{x:[a for i in range(17)]},rate=1,step=1)',
                     'N.reptile(m,set({}," ",[a,b]),rate=1,step=1)'):
            with self.subTest(expr=expr), self.assertRaises(LanguageError):
                evaluate(expr)

    def test_ide_exposes_the_two_timescales(self):
        params = analyze(IMPORT + ' N.reptile(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params], ['model', 'tasks', 'rate', 'step', 'plasticity'])
        self.assertIn('adapt', [i['label'] for i in analyze(IMPORT + ' N.')['completions']])


if __name__ == '__main__':
    unittest.main()
