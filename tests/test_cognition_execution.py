"""Run the chosen learning route with a real tool and independent program probes."""
import unittest

from chaos import Final, Framework, ProviderSpec, Registry, RunFailed, Settings, ToolSpec


SOURCE = '''
import "std/cognition" as C;
agent reader { provider:"fixture.reader",tools:[] }
async fn sense(x) { tool("fixture.read",x) }
if input.mode == "episode" {
  await C.episode("trial",input.signals,input.task,input.library,input.readings,budget=input.budget)
} else {
  let state = get(input,"state",C.create(input.route));
  let observer = if input.mode == "offline" { null }
                 else if input.mode == "agent" { reader } else { sense };
  let job = C.run(state,input.signals,input.task,input.library,input.pool,observer,budget=input.budget);
  if input.mode == "cold" { type_of(job) } else { await job }
}
'''
LINE = [['mul', 3], ['add', 1]]
MAG = LINE + [['abs']]
SIGNED = dict(name='instrument', train=[dict(input=1, expect=4), dict(input=2, expect=7)],
              holdout=[dict(input=-2, expect=-5)])
UNSIGNED = dict(SIGNED, holdout=[dict(input=-2, expect=5)])
SIGNALS = dict(calibrated=True, portable=False)


class CognitionExecutionTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.answer = 8
        registry = Registry()
        registry.register_tool(ToolSpec('fixture.read', self.read, effect='read'))
        registry.register_provider(ProviderSpec('fixture.reader', self.agent))
        self.app = Framework(settings=Settings(':memory:'), registry=registry)
        self.addCleanup(self.app.close)
        self.app.create_project('p', source=SOURCE, capabilities=['fixture.read'])

    def read(self, x, context):
        self.calls.append(('tool', x))
        return self.answer

    def agent(self, request, context):
        self.calls.append(('agent', request.input))
        return Final(abs(3 * request.input + 1))

    def execute(self, project='p', **options):
        data = dict(mode='tool', route='observe', signals=SIGNALS, task=UNSIGNED,
                    library={'prior': MAG}, pool=[3, -1, -3], budget=4,
                    readings=[dict(input=x, expect=abs(3*x+1)) for x in (3, -1, -3)])
        data.update(options)
        self.calls.clear()
        handle = self.app.start(project, 1, data, mode='source')
        try:
            return handle.result(45)
        finally:
            self.probes = [event['payload'] for event in handle.watch()
                           if event['type'] == 'program.probe.completed']

    def test_only_the_selected_route_can_call_the_observer_or_probe(self):
        self.assertEqual(self.execute(mode='cold'), 'Task')
        self.assertEqual((self.calls, self.probes), ([], []))
        for route, outcome, steps, tried in [('fresh', 'rejected', None, 1),
                                             ('inherit', 'passed', MAG, 1),
                                             ('abstain', 'abstained', None, 0)]:
            with self.subTest(route=route):
                r = self.execute(route=route)
                self.assertEqual((r['route'], r['outcome'], r['steps']), (route, outcome, steps))
                self.assertEqual((r['tried'], r['queries'], self.calls), (tried, 0, []))
                self.assertEqual([p['passed'] for p in self.probes], [bool(steps)] if tried else [])

    def test_live_branch_path_matches_calls_and_skips_the_other_leaf(self):
        tree = dict(signal='portable', yes=dict(route='observe'), no=dict(route='inherit'))
        state = dict(schema=1, generation=1, tree=tree)
        for active in (False, True):
            r = self.execute(state=state, signals=dict(SIGNALS, portable=active))
            self.assertEqual(r['path'], [dict(signal='portable', value=active)])
            self.assertEqual(r['route'], 'observe' if active else 'inherit')
            self.assertEqual(self.calls, [('tool', -3)] if active else [])
            self.assertEqual([p['passed'] for p in self.probes], [True])

    def test_changed_holdout_never_changes_the_query_or_retries_a_failed_program(self):
        hashes = []
        for task, passed in ((UNSIGNED, True), (SIGNED, False)):
            r = self.execute(task=task)
            self.assertEqual((r['route'], r['tried'], r['queries']), ('observe', 2, 1))
            self.assertEqual(self.calls, [('tool', -3)])
            self.assertEqual([(h['input'], h['actual']) for h in r['history']], [(-3, 8)])
            self.assertEqual(r['outcome'], 'passed' if passed else 'rejected')
            self.assertEqual(r['steps'], MAG if passed else None)
            self.assertEqual([p['passed'] for p in self.probes], [passed])
            hashes.append(self.probes[0]['definitionHash'])
        self.assertEqual(hashes[0], hashes[1])
        self.answer = -8
        self.assertEqual(self.execute(task=SIGNED)['steps'], LINE)
        self.assertNotEqual(self.probes[0]['definitionHash'], hashes[0])

    def test_unavailable_uninformative_or_contradictory_observation_abstains(self):
        self.answer = 42  # Neither candidate predicts this reading.
        for options, queries in [({'mode': 'offline'}, 0), ({'pool': [3, 4]}, 0), ({}, 1)]:
            with self.subTest(options=options):
                r = self.execute(**options)
                self.assertEqual((r['outcome'], r['steps'], r['queries']), ('abstained', None, queries))
                self.assertEqual(self.calls, [('tool', -3)] * queries)
                self.assertEqual(self.probes, [])

    def test_odd_split_funds_one_more_fresh_candidate_and_identical_recipes_skip_tools(self):
        # On these points the inherited function needs one attempt, fresh needs three.
        task = dict(UNSIGNED, train=[dict(input=x, expect=abs(3*x+1)) for x in (-2, 0, 2)],
                    holdout=[dict(input=-4, expect=11)])
        r = self.execute(task=task, budget=4)
        self.assertEqual((r['outcome'], r['tried'], r['steps']), ('abstained', 3, None))
        self.assertEqual((self.calls, self.probes), ([], []))
        r = self.execute(task=task, budget=5)
        self.assertEqual((r['outcome'], r['tried'], r['steps']), ('passed', 4, MAG))
        self.assertEqual((r['queries'], self.calls), (0, []))
        self.assertEqual([p['passed'] for p in self.probes], [True])

    def test_disjoint_inputs_and_bounds_checked_before_first_effect(self):
        for options in (dict(pool=[-3, -2]), dict(pool=[-3, 1]), dict(pool=[-3, -3]),
                        dict(pool=[-3, True]), dict(budget=1), dict(budget=9),
                        dict(task=dict(UNSIGNED, holdout=[])), dict(signals={'ok': 1}),
                        dict(mode='episode', readings=[dict(input=-3, expect=8), dict(input=-2, expect=5)]),
                        dict(mode='episode', readings=[dict(input=-3, expect=8), dict(input=4, expect=True)])):
            with self.subTest(options=options):
                with self.assertRaises(RunFailed):
                    self.execute(**options)
                self.assertEqual((self.calls, self.probes), ([], []))

    def test_registered_agent_gets_only_the_chosen_integer_and_tool_requires_permission(self):
        self.assertEqual(self.execute(mode='agent')['steps'], MAG)
        self.assertEqual(self.calls, [('agent', -3)])
        self.app.create_project('denied', source=SOURCE, capabilities=[])
        with self.assertRaisesRegex(RunFailed, 'fixture.read'):
            self.execute(project='denied')
        self.assertEqual((self.calls, self.probes), ([], []))
        self.answer = True
        with self.assertRaises(RunFailed):
            self.execute()
        self.assertEqual((self.calls, self.probes), ([('tool', -3)], []))

    def test_offline_episode_scores_match_live_routes_but_expose_only_feedback(self):
        for task, fresh, inherited, observed in [(UNSIGNED, -10, 10, 9), (SIGNED, 10, -10, -11)]:
            result = self.execute(mode='episode', task=task)
            self.assertEqual(self.calls, [])
            self.assertEqual(len(self.probes), 2)
            self.assertEqual(result, dict(id='trial', signals=SIGNALS,
                                         scores=dict(fresh=fresh, inherit=inherited, observe=observed, abstain=0)))
        row = self.execute(mode='episode', library=dict(prior=LINE), task=SIGNED)
        self.assertEqual(row['scores']['observe'], 10)
        self.assertEqual(len(self.probes), 1)
        self.assertEqual(self.calls, [])
