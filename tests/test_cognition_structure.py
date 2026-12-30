"""Learn tree edits from training scores. Independent review can only veto an edit."""
from itertools import product
from random import Random
import unittest
from unittest.mock import patch

from chaos import Evaluator, Framework, LanguageError, RunFailed, Settings
from chaos import compile_executable, load_executable
from chaos.ide_language import analyze, format_source
from chaos.modules import ProgramBundle


IMPORT = 'import "std/cognition" as C; '
EVOLVE = IMPORT + 'await C.evolve(input.state,input.training,input.review)'
PLAN = IMPORT + 'C.plan(input.state,input.signals)'
REVISE = IMPORT + 'await C.revise("tree",input.expected,input.training,input.review)'
CAPS = ['memory.read', 'memory.compare_exchange']
FRESH = dict(route='fresh')
INHERIT = dict(route='inherit')
OBSERVE = dict(route='observe')
BASE = dict(schema=1, generation=0, tree=FRESH)
SPLIT = dict(schema=1, generation=1, tree=dict(signal='local', yes=INHERIT, no=FRESH))


def row(name, local, fresh, inherit, uncertain=False, observe=9):
    return dict(id=name, signals=dict(local=local, uncertain=uncertain),
                scores=dict(fresh=fresh, inherit=inherit, observe=observe, abstain=0))


TRAIN = [row('a', True, -10, 10), row('b', False, 10, -10),
         row('c', True, -10, 10, True), row('d', False, 10, -10, True)]
REVIEW = [row('x', True, -10, 10), row('y', False, 10, -10)]
REVERSED = [row('x', True, -10, 10), row('y', True, -10, 10, True),
            row('z', True, 10, -10)]


class CognitionStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evolve = ProgramBundle(EVOLVE)
        cls.plan = ProgramBundle(PLAN)

    def edit(self, state=BASE, training=TRAIN, review=REVIEW):
        request = dict(state=state, training=training, review=review)
        return Evaluator().run(self.evolve, {'input': request})

    def test_search_matches_exhaustive_single_edits_and_independent_veto(self):
        # Compare the optimized partition sums to direct execution of every
        # legal replacement, pruning and pair of leaf actions for each split.
        rng = Random(306)
        routes = ['fresh', 'inherit', 'observe', 'abstain']

        def parent(keys, depth):
            if not keys or depth == 0 or rng.random() < .26:
                return dict(route=rng.choice(routes))
            name = rng.choice(keys)
            rest = [k for k in keys if k != name]
            return dict(signal=name, yes=parent(rest, depth-1), no=parent(rest, depth-1))

        def branch_count(tree):
            if 'route' in tree:
                return 0
            return 1 + branch_count(tree['yes']) + branch_count(tree['no'])

        def edits(tree, keys, depth):
            for route in routes:
                yield dict(route=route)
            if 'route' in tree:
                if depth:
                    for key, yes, no in product(keys, routes, routes):
                        yield dict(signal=key, yes=dict(route=yes), no=dict(route=no))
            else:
                rest = [k for k in keys if k != tree['signal']]
                for side in ['yes', 'no']:
                    for subtree in edits(tree[side], rest, depth-1):
                        yield {**tree, side: subtree}

        def sample(i, keys):
            return dict(id=str(i), signals={k: rng.choice([True, False]) for k in keys},
                        scores=dict(fresh=rng.choice([-10, 0, 10]), inherit=rng.choice([-10, 0, 10]),
                                    observe=rng.choice([-11, -10, -1, 0, 9, 10]), abstain=0))

        def score(node, item):
            while 'route' not in node:
                node = node['yes' if item['signals'][node['signal']] else 'no']
            return item['scores'][node['route']]

        for generation in range(48):
            with self.subTest(generation=generation):
                keys = list('abcd')[:1+generation%4]
                tree = parent(keys, generation%3)
                training = [sample(i, keys) for i in range(rng.randint(2, 8))]
                review = [sample(20+i, keys) for i in range(rng.randint(1, 6))]
                state = dict(schema=1, generation=generation, tree=tree)
                result = self.edit(state, training, review)
                candidates = [tree, *edits(tree, keys, 2)]

                def rank(candidate):
                    return sum(score(candidate, x) for x in training), -branch_count(candidate)

                selected = result['candidate']['tree']
                self.assertIn(selected, candidates)
                optimum = max(map(rank, candidates))
                self.assertEqual(result['trainingBefore'], rank(tree)[0])
                self.assertEqual(result['trainingAfter'], optimum[0])
                if optimum[0] > rank(tree)[0]:
                    self.assertEqual(rank(selected), optimum)
                else:
                    self.assertEqual(selected, tree)
                delta = [score(selected, x) - score(tree, x) for x in review]
                accepted = min(delta) >= 0 and max(delta) > 0
                self.assertIs(result['accepted'], accepted)
                expected = dict(schema=1, generation=generation+1, tree=selected) if accepted else state
                self.assertEqual(result['state'], expected)

    def test_frozen_proposal_can_be_rejected_despite_higher_average(self):
        first = self.edit()
        self.assertEqual((first['accepted'], first['operation'], first['state']), (True, 'split', SPLIT))
        self.assertEqual((first['before'], first['after']), ([-10, 10], [10, 10]))
        for review in (REVERSED, [REVIEW[1]]):
            rejected = self.edit(review=review)
            self.assertEqual(rejected['candidate'], first['candidate'])
            self.assertEqual((rejected['accepted'], rejected['state']), (False, BASE))
            if review == REVERSED:
                self.assertGreater(sum(rejected['after']), sum(rejected['before']))
                self.assertEqual((rejected['improved'], rejected['regressed']), ([0, 1], [2]))
        self.assertEqual(self.edit(training=TRAIN[::-1])['state'], SPLIT)

    def test_specialize_one_leaf_then_prune_and_replace(self):
        # Both leaves could improve. The larger gain (+19 vs +10) wins,
        # with the untouched sibling left for a future generation.
        training = [row('u', True, 0, -10, True), TRAIN[0],
                    row('b', False, 0, 10), row('d', False, 10, -10, True, observe=-1)]
        second = self.edit(SPLIT, training, [row('v', True, 0, -10, True), REVIEW[1]])
        self.assertEqual((second['trainingBefore'], second['trainingAfter']), (10, 29))
        sub = dict(signal='uncertain', yes=OBSERVE, no=INHERIT)
        tree = dict(schema=1, generation=2, tree=dict(signal='local', yes=sub, no=FRESH))
        self.assertEqual((second['operation'], second['state']), ('split', tree))
        for local, uncertain, route in [(True, True, 'observe'), (True, False, 'inherit'),
                                        (False, True, 'fresh')]:
            signals = dict(local=local, uncertain=uncertain)
            result = Evaluator().run(self.plan, {'input': dict(state=tree, signals=signals)})
            self.assertEqual((result['route'], len(result['path'])), (route, 2 if local else 1))
        training = [row('a', True, -10, -10), row('b', False, -10, -10)]
        review = [row('v', True, -10, -10), row('w', False, -10, -10)]
        pruned = self.edit(tree, training, review)
        self.assertEqual(pruned['operation'], 'prune')
        self.assertEqual(pruned['state'], dict(schema=1, generation=3, tree=OBSERVE))
        self.assertEqual(self.edit(BASE, training, review)['operation'], 'replace')
        same = self.edit(pruned['state'], training, review)
        self.assertEqual((same['operation'], same['accepted'], same['state']),
                         ('unchanged', False, pruned['state']))

    def test_compiled_and_formatted_calls_leave_the_parent_and_samples_intact(self):
        source = IMPORT + '''
            let start = C.create();
            let t = C.evolve(start,input.training,input.review);
            let answer = await t;
            let decide = C.compile(answer.state);
            [start,type_of(t),answer.state,input.training,input.review,
             map(decide,[input.training[0].signals,input.training[1].signals])]
        '''
        self.assertFalse(analyze(source)['diagnostics'])
        image = load_executable(compile_executable(format_source(source)))
        request = dict(training=TRAIN, review=REVIEW)
        self.assertEqual(Evaluator().run(image, {'input': request}), [
            BASE, 'Task', SPLIT, TRAIN, REVIEW,
            [dict(route='inherit', path=[dict(signal='local', value=True)]),
             dict(route='fresh', path=[dict(signal='local', value=False)])]])

    def test_validate_even_the_unvisited_branch_before_planning(self):
        branch = dict(signal='uncertain', yes=INHERIT, no=FRESH)
        signals = dict(local=False, uncertain=False, third=True)
        for hidden in (dict(route='unknown'), dict(route='observe', extra=1), SPLIT['tree'],
                       dict(branch, yes=dict(signal='third', yes=OBSERVE, no=FRESH))):
            state = dict(SPLIT, tree=dict(SPLIT['tree'], yes=hidden))
            with self.subTest(tree=hidden), self.assertRaises(LanguageError):
                Evaluator().run(self.plan, {'input': dict(state=state, signals=signals)})
        state = dict(SPLIT, tree=dict(SPLIT['tree'], yes=branch))
        for malformed in (dict(local=False), dict(local=False, uncertain=1)):
            with self.assertRaises(LanguageError):
                Evaluator().run(self.plan, {'input': dict(state=state, signals=malformed)})

    def test_reject_overlapping_ids_and_malformed_episode_evidence(self):
        r = REVIEW[0]
        for bad in (dict(r, id='a'), dict(r, id=''), dict(r, data=[1]),
                    dict(r, signals=dict(local=True)), dict(r, signals=dict(local=1, uncertain=True)),
                    dict(r, scores=dict(r['scores'], fresh=True)),
                    dict(r, scores=dict(r['scores'], observe=8)),
                    dict(r, scores=dict(r['scores'], abstain=10))):
            with self.subTest(row=bad), self.assertRaises(LanguageError):
                self.edit(review=[bad])
        for training, review in ((TRAIN[:1], REVIEW), (TRAIN, []), (TRAIN + [TRAIN[0]], REVIEW)):
            with self.assertRaises(LanguageError):
                self.edit(training=training, review=review)


class CognitionRevisionTests(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('p', source=REVISE, capabilities=CAPS)
        self.store = self.app._store

    def revise(self, expected=0, review=REVIEW, project='p'):
        request = dict(expected=expected, training=TRAIN, review=review)
        return self.app.start(project, 1, request, mode='source').result(45)

    def test_rejected_or_stale_proposal_never_advances_revision(self):
        first = self.revise(review=REVERSED)
        self.assertEqual((first['status'], first['revision']), ('retained', 0))
        self.assertFalse(self.store.memory_read('p', 'tree')['exists'])
        accepted = self.revise()
        self.assertEqual((accepted['status'], accepted['revision']), ('stored', 1))
        with patch.object(self.store, 'memory_compare_exchange', wraps=self.store.memory_compare_exchange) as cas:
            self.assertEqual(self.revise(), dict(status='conflict', revision=1))
            self.assertEqual(self.revise(1)['status'], 'retained')
            cas.assert_not_called()
        self.assertEqual(self.store.memory_read('p', 'tree'),
                         dict(key='tree', exists=True, revision=1, value=SPLIT))

    def test_other_writer_keeps_its_policy_without_retry(self):
        exchange = self.store.memory_compare_exchange
        rival = dict(SPLIT, tree=OBSERVE)

        def race(project_id, key, revision, value):
            self.store.memory_put(project_id, key, rival)
            return exchange(project_id, key, revision, value)

        with patch.object(self.store, 'memory_compare_exchange', side_effect=race) as cas:
            self.assertEqual(self.revise(), dict(status='conflict', revision=1))
            cas.assert_called_once()
        self.assertEqual(self.store.memory_get('p', 'tree'), rival)

    def test_cold_and_read_only_callers_cannot_install_a_policy(self):
        source = REVISE.replace('await C.revise', 'let cold = C.revise') + '; type_of(cold)'
        self.app.create_project('idle', source=source, capabilities=[])
        with patch.object(self.store, 'memory_read', wraps=self.store.memory_read) as read:
            self.assertEqual(self.revise(project='idle'), 'Task')
            read.assert_not_called()
        self.app.create_project('reader', source=REVISE, capabilities=CAPS[:1])
        with self.assertRaisesRegex(RunFailed, 'memory.compare_exchange'):
            self.revise(project='reader')
        self.assertFalse(self.store.memory_read('reader', 'tree')['exists'])
