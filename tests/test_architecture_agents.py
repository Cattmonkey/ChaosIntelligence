"""Exercise learned roles through live Chaos Agents and a local provider."""

from copy import deepcopy
import json
import unittest

from chaos import Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, Settings
from chaos.language import Agent, ResourceLimit
from chaos.modules import ProgramBundle
from examples.feedback.architecture_study import DEMAND, EXAMS, ROUTE_POINT, SHIFT_AFTER, TASKS, TRAIN


IMPORT = 'import "std/architecture" as A; '
PROTOTYPE = '''
    agent base {
        provider:"fixture.math", route:"numeric", prompt:"Independent calculation",
        tools:["fixture.read"], level:"platform", maxSteps:1
    }
'''
RUN = 'await A.run(input.state,input.name,input.x,workers=base)'
LIVE = IMPORT + PROTOTYPE + RUN
SQUARE = dict(arity=1, sources=[[0]], weights=[1], activation='square')
RELU = dict(arity=1, sources=[[0]], weights=[1], activation='relu')
SUM = dict(arity=2, sources=[[0], [1]], weights=[1, 1], activation='linear')
TEAM = dict(arity=2, stages=[
    dict(operator=SQUARE, inputs=[dict(axis=0)]),
    dict(operator=RELU, inputs=[dict(axis=1)]),
    dict(operator=SUM, inputs=[dict(stage=0), dict(stage=1)]),
])
SPECS = dict(op1=SQUARE, op3=RELU, op5=SUM, team5=TEAM, team6=TEAM)


def target(name, p):
    a, b = p
    return dict(a=a**2, b=b**2, c=max(0, a), d=max(0, b),
                e=a**2 + max(0, b), f=b**2 + max(0, a))[name]


def answer(query):
    args = query['args']
    op = query['id']
    if op == 'op1':
        return args[0] ** 2
    if op == 'op3':
        return max(0, args[0])
    if op == 'op5':
        return sum(args)
    return target('e', args)


def arguments(state, name='e', point=ROUTE_POINT):
    return dict(state=state, name=name, x=list(point))


class ArchitectureAgents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        step = ProgramBundle(IMPORT + '''
            fn examine(name) { input.exams[name] }
            await A.step(input.state,input.job,examine)
        ''')
        assess = ProgramBundle(IMPORT + 'A.assess(input.state,input.sample)')
        cls.live = ProgramBundle(LIVE)
        state = Evaluator().run(IMPORT + 'A.create(2)')
        for name in TASKS:
            rows = [dict(x=list(p), y=target(name, p)) for p in TRAIN]
            tests = [dict(x=list(p), y=target(name, p)) for p in EXAMS[name]]
            data = dict(state=state, job=dict(name=name, train=rows), exams={name: tests})
            decision = Evaluator().run(step, {'input': data})
            if not decision['accepted']:
                raise AssertionError((name, decision['reason']))
            state = decision['state']
            if name == 'a':
                cls.single = state
        cls.learned = state

        def advance(s, event, shift=False):
            name, p = event
            observed = target(name, p) + int(shift and name == 'e')
            sample = dict(name=name, x=list(p), y=observed)
            result = Evaluator().run(assess, {'input': dict(state=s, sample=sample)})
            return result['state']

        # Fork after four successes per composed task. Observe the precise
        # boundary where a second failure disbands only the affected team.
        for event in DEMAND[:SHIFT_AFTER]:
            state = advance(state, event)
        cls.clean = cls.shifted = state
        for i, event in enumerate(DEMAND[SHIFT_AFTER:SHIFT_AFTER + 3]):
            cls.clean = advance(cls.clean, event)
            cls.shifted = advance(cls.shifted, event, shift=True)
            if i == 0:
                cls.one_miss = cls.shifted

    def test_specialization_creates_real_agents_without_inheriting_tools(self):
        src = ProgramBundle(IMPORT + PROTOTYPE + '''
            let agents = A.agents(input,base);
            [agent_info(base),agents,[agent_info(agents[k]) for k in keys(agents)]]
        ''')
        for state, roles in [
            (self.single, []), (self.clean, list(SPECS)), (self.shifted, ['op1', 'op3', 'op5', 'team6'])
        ]:
            owner = Evaluator()
            base, agents, info = owner.run(src, {'input': state})
            self.assertEqual(base['config']['tools'], ['fixture.read'])
            self.assertEqual(base['config']['level'], 'platform')
            self.assertCountEqual(agents, ['general', *roles])
            descriptors = {d['name']: d for d in info}
            for role, worker in agents.items():
                self.assertIsInstance(worker, Agent)
                self.assertIs(worker.owner, owner)
                definition = descriptors['arch_' + role]
                self.assertEqual(definition['kind'], 'agent')
                config = definition['config']
                self.assertEqual(config['tools'], [])
                self.assertEqual(config['level'], 'worker')
                self.assertEqual((config['provider'], config['route']), ('fixture.math', 'numeric'))
                self.assertIn('Independent calculation', config['prompt'])
                if role != 'general':
                    prompt = config['prompt']
                    spec, _ = json.JSONDecoder().raw_decode(prompt[prompt.index('{'):])
                    self.assertEqual(spec, SPECS[role])

    def test_registered_provider_observes_only_the_required_ports_and_expressions(self):
        calls = []

        def provider(request, context):
            calls.append(request)
            return Final(json.dumps(answer(request.input)))

        registry = Registry()
        registry.register_provider(ProviderSpec('fixture.math', provider))
        with Framework(settings=Settings(':memory:'), registry=registry) as app:
            app.create_project('actors', source=LIVE, capabilities=[])
            for state, name, team in [
                (self.learned, 'e', None), (self.clean, 'e', 'team5'), (self.clean, 'f', 'team6'),
                (self.one_miss, 'e', 'team5'), (self.shifted, 'e', None), (self.shifted, 'f', 'team6'),
            ]:
                with self.subTest(events=state['bank']['events'], name=name, team=team):
                    calls.clear()
                    result = app.start('actors', 1, arguments(state, name), mode='source').result(45)
                    parents = ['a', 'd'] if name == 'e' else ['b', 'c']
                    x, y = ROUTE_POINT if name == 'e' else reversed(ROUTE_POINT)
                    ports = {team: [x, y]} if team else dict(op1=[x], op3=[y], op5=[x**2, max(0, y)])
                    waves = [[name]] if team else [parents, [name]]
                    self.assertEqual(result, dict(
                        value=target(name, ROUTE_POINT), actors=list(ports), waves=waves,
                        trace=[k for wave in waves for k in wave]))
                    self.assertCountEqual([r.name for r in calls], ['arch_' + k for k in ports])
                    self.assertEqual(calls[-1].name, 'arch_' + (team or 'op5'))
                    for request in calls:
                        role = request.name.removeprefix('arch_')
                        self.assertEqual((request.tools, request.history, request.max_steps), ({}, [], 1))
                        self.assertEqual(request.input, dict(id=role, expression=SPECS[role], args=ports[role]))

    def test_general_agent_before_transfer_has_a_single_projected_argument(self):
        seen = []

        def handle(name, config, query):
            seen.append((name, query))
            return answer(query)

        value = Evaluator(agent_handler=handle).run(self.live, {'input': arguments(self.single, 'a')})
        self.assertEqual(value['actors'], ['general'])
        self.assertEqual(value['value'], ROUTE_POINT[0] ** 2)
        self.assertEqual(seen, [('arch_general', dict(id='op1', args=[ROUTE_POINT[0]], expression=SQUARE))])

    def test_async_and_sync_functions_share_the_same_wave_barrier(self):
        source = IMPORT + '''
            async fn square(q) { await sleep(0.001); q.args[0] ** 2 }
            fn rectifier(q) { max([0,q.args[0]]) }
            async fn add(q) { await sleep(0); sum(q.args) }
            await A.run(input.state,input.name,input.x,workers={op1:square,op3:rectifier,op5:add})
        '''
        args = arguments(self.shifted, 'e', (-2, -3))
        actual = Evaluator().run(source, {'input': args})
        self.assertEqual(actual, dict(value=4, trace=['a', 'd', 'e'], waves=[['a', 'd'], ['e']],
                                      actors=['op1', 'op3', 'op5']))

    def test_shared_dependency_runs_once_across_multiple_waves(self):
        # A diamond with two paths from a to f. Only the final sum changes.
        state = deepcopy(self.learned)
        state['bank']['nodes'][-1].update(parents=['a', 'e'], sources=[['a'], ['e']])
        calls = []

        def handle(name, config, query):
            calls.append(name)
            return answer(query)

        result = Evaluator(agent_handler=handle).run(self.live, {'input': arguments(state, 'f')})
        self.assertEqual(result['waves'], [['a', 'd'], ['e'], ['f']])
        self.assertEqual(result['value'], 2 * ROUTE_POINT[0] ** 2 + ROUTE_POINT[1])
        self.assertCountEqual(calls, ['arch_op1', 'arch_op3', 'arch_op5', 'arch_op5'])

    def test_worker_veto_prevents_downstream_execution_and_fallback(self):
        for state, role, bad in [
            (self.learned, 'arch_op1', True), (self.learned, 'arch_op1', 'true'),
            (self.learned, 'arch_op3', 2.001), (self.clean, 'arch_team5', 4),
        ]:
            calls = []

            def handle(name, config, query):
                calls.append(name)
                return bad if name == role else answer(query)

            args = arguments(state, 'e', (1, 2))
            with self.subTest(role=role, bad=bad), self.assertRaises(LanguageError) as error:
                Evaluator(agent_handler=handle).run(self.live, {'input': args})
            self.assertEqual(error.exception.value, 'Specialist output failed numerical verification')
            self.assertEqual(calls.count(role), 1)
            self.assertNotIn('arch_op5', calls)

    def test_model_text_must_contain_one_bounded_json_number(self):
        data = {'input': arguments(self.clean, 'f')}

        def invoke(text):
            return Evaluator(agent_handler=lambda *a: text).run(self.live, data)

        self.assertEqual(invoke('7.75')['value'], 7.75)
        self.assertEqual(invoke('7.75' + ' ' * 60)['value'], 7.75)
        for text in ['"7.75"', '7.75 kg', '7.75 7.75', '[7.75]', '7.75' + ' ' * 61]:
            with self.subTest(text=text), self.assertRaises(LanguageError) as error:
                invoke(text)
            self.assertNotIsInstance(error.exception, ResourceLimit)

    def test_invalid_graph_or_missing_worker_fails_before_first_effect(self):
        missing = IMPORT + PROTOTYPE + '''
            await A.run(input.state,input.name,input.x,workers={op1:base,op3:base})
        '''
        calls = []
        for change in [
            dict(parents=['d']), dict(sources=[['e'], ['d']], parents=['e', 'd']),
            dict(sources=[['a'], ['f']], parents=['a', 'f']), dict(provider='fixture.math'), None,
        ]:
            data = arguments(deepcopy(self.learned))
            if change:
                data['state']['bank']['nodes'][4].update(change)
            source = self.live if change else missing
            with self.subTest(change=change), self.assertRaises(LanguageError) as error:
                Evaluator(agent_handler=lambda *a: calls.append(a)).run(source, {'input': data})
            self.assertNotIsInstance(error.exception, ResourceLimit)
            self.assertEqual(calls, [])
