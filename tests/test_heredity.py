"""Exercise software policy inheritance through the ordinary Chaos scheduler."""
import json
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, Settings, compile_executable, load_executable
from chaos.evaluation import evaluate
from chaos.harness import NativeHarness
from chaos.ide_language import analyze
from chaos.language import Native


IMPORT = 'import "std/heredity" as H;\n'
START = IMPORT + 'let old = H.create([0], [0], [4]);\n'
GENERATION = 'H.step(old, [1], [2], score, cut=0, index=0, delta=1)'
CALIBRATE = IMPORT + '''
let old = H.create([3,0], [0,0], [4,4]);
fn score(c) {
  map(fn(x) { -abs(c.genes[0]*x+c.genes[1]-(3*x+1)) }, c.cases)
}
let r = await H.step(old, [1,2], [0,1,2], score, cut=1, index=1, delta=-1);
[old, r]
'''


class HeredityTests(unittest.TestCase):
    def test_cross_mutate_and_retain_full_lineage_in_source_and_image(self):
        self.assertEqual(analyze(CALIBRATE)['diagnostics'], [])
        old, result = Evaluator().run(CALIBRATE)
        self.assertEqual([old, result], Evaluator().run(load_executable(compile_executable(CALIBRATE))))
        self.assertEqual(old, dict(genes=[3, 0], lower=[0, 0], upper=[4, 4], generation=0))
        self.assertEqual(result['state'], dict(old, genes=[3, 1], generation=1))
        self.assertTrue(result['accepted'])
        self.assertEqual(result['winner'], 'child')
        self.assertEqual(result['lineage'], dict(parent=[3, 0], mate=[1, 2], child=[3, 1],
                                                 generation=1, cut=1, index=1, delta=-1, proposal=None))
        self.assertEqual(result['trials'], [
            dict(origin='parent', genes=[3, 0], scores=[-1, -1, -1]),
            dict(origin='mate', genes=[1, 2], scores=[-1, -1, -3]),
            dict(origin='child', genes=[3, 1], scores=[0, 0, 0]),
        ])
        resumed = Evaluator().run(IMPORT + '''
          fn score(c) { [c.genes[1]] }
          await H.step(input, [0,0], [null], score, cut=2, index=1, delta=1)
        ''', {'input': json.loads(json.dumps(result['state']))})
        self.assertEqual(resumed['state'], dict(old, genes=[3, 2], generation=2))

    def test_cross_clips_only_the_mutated_coordinate_and_supports_endpoints(self):
        answer = Evaluator().run(IMPORT + '''
          let s = H.create([0,-2.5,1], [0,-3,1], [2,1,1]);
          [H.cross(s,[2,0,1],1,0,0.25), H.cross(s,[2,0,1],0,1,99),
           H.cross(s,[2,0,1],3,1,-99), H.cross(s,[2,0,1],0,2,1)]
        ''')
        self.assertEqual(answer, [[0.25, 0, 1], [2, 1, 1], [0, -3, 1], [2, 0, 1]])

    def test_strict_dominance_requires_each_case_and_unique_best(self):
        for scores, expected in [
            ([[1, 0], [1, 1], [1, 1]], 'parent'),    # two equally good challengers
            ([[1, 0], [2, 0], [1, 2]], 'parent'),    # incomparable challengers
            ([[1, 1], [2, 0], [0, 8]], 'parent'),    # higher total cannot hide a regression
            ([[1, 1], [0, 0], [1, 1]], 'parent'),    # incumbent tie
            ([[1, 1], [1, 3], [1, 2]], 'mate'),
            ([[1, 1], [1, 3], [2, 3]], 'child'),
        ]:
            with self.subTest(scores=scores):
                r = Evaluator().run(START + '''
                  fn score(c) { input[c.genes[0]] }
                  await H.step(old,[1],[0,1],score,cut=0,index=0,delta=1)
                ''', {'input': scores})
                self.assertEqual(r['winner'], expected)
                self.assertEqual(r['accepted'], expected != 'parent')
                self.assertEqual(r['state']['generation'], 1)
                self.assertEqual(r['state']['genes'], [{'parent': 0, 'mate': 1, 'child': 2}[expected]])

    def test_inherit_learning_rate_without_inheriting_or_mutating_trained_weights(self):
        # One terminal Q update at state 0. For a candidate rate r the updated
        # readout at state x is r*(2+x/2), with the hidden unit still active.
        result, model = Evaluator().run(IMPORT + '''
          import "std/neural" as N;
          import "std/reinforce" as Q;
          let s = H.create([0.25], [0.1], [1]);
          let model = [N.dense([[0.5,1]], [0], "relu"), N.dense([[0]], [0])];
          fn score(c) {
            let q = Q.create(model, rate=c.genes[0]);
            let updated = Q.learn(q, [0], [1], 1, [], [], true);
            map(fn(x){-abs(1 + x*0.25 - Q.value(updated.learner,[x],[1]))},c.cases)
          }
          let result = await H.step(s,[0.75],[-1,1],score,cut=0,index=0,delta=-0.25);
          [result,model]
        ''')
        self.assertEqual(result['state']['genes'], [0.5])
        self.assertEqual([r['scores'] for r in result['trials']],
                         [[-0.375, -0.625], [-0.375, -0.625], [0, 0]])
        self.assertEqual(model[1]['weights'], [[0]])
        self.assertEqual(model[1]['bias'], [0])

    def test_full_width_generation_and_process_json_budget(self):
        result = Evaluator().run(IMPORT + '''
          let n = range(16);
          let z = map(fn(x){0}, n);
          let s = H.create(z,z,map(fn(x){20}, n));
          async fn propose(c) { c.upper }
          async fn score(c) { map(fn(x){sum(c.genes)},c.cases) }
          await H.step(s,n,n,score,cut=8,index=0,delta=1,propose=propose)
        ''')
        self.assertEqual(result['winner'], 'proposal')
        self.assertEqual(len(result['trials']), 4)
        self.assertEqual(result['trials'][3]['scores'], [320] * 16)
        for case in ('z' * 40000, float('nan')):
            with self.assertRaises(LanguageError):
                Evaluator().run(START + '''
                  await H.step(old,[1],[input],fn(c){[1]},cut=0,index=0,delta=1)
                ''', {'input': case})

    def test_cold_task_and_identical_vectors_only_evaluated_once(self):
        result = Evaluator().run(START + '''
          var calls = 0;
          async fn f(c) { calls = calls + 1; [1] }
          let pending = H.step(old,[0],[1],f,cut=0,index=0,delta=-4,propose=fn(c){[0]});
          let before = calls;
          let r = await pending;
          [before, calls, r.accepted, length(r.trials), r.lineage.proposal]
        ''')
        self.assertEqual(result, [0, 1, False, 1, [0]])

    def test_rendezvous_requires_concurrent_evaluations_with_stable_order(self):
        result = Evaluator().run(START + '''
          let start = channel();
          async fn score(c) {
            let n = c.genes[0];
            if n == 0 {
              await channel_receive(start); await channel_receive(start)
            } else { await channel_send(start,n) };
            [n]
          }
          let r = await ''' + GENERATION + ''';
          [r.winner, map(fn(t) { t.origin }, r.trials)]
        ''')
        self.assertEqual(result, ['child', ['parent', 'mate', 'child']])

    def test_model_agent_receives_only_numeric_family_and_candidate_must_be_scored(self):
        code = START + '''
          agent proposer {provider:"model", role:"planner", tools:[], prompt:"Propose one vector."}
          fn score(c) { [-abs(c.genes[0] - c.cases[0].target)] }
          await H.step(old,[1],input,score,cut=0,index=0,delta=1,propose=proposer)
        '''
        definition = {'kind': 'agent', 'name': 'proposer', 'config': {
            'provider': 'model', 'role': 'planner', 'tools': [], 'prompt': 'Propose one vector.'}}
        brief = dict(parent=[0], mate=[1], child=[2], lower=[0], upper=[4], generation=1)
        row = dict(definition=definition, input=brief, actions=[{'final': [3]}])
        with patch.object(Settings, 'resolve', side_effect=AssertionError('live settings')), \
             patch.object(NativeHarness, '_client', side_effect=AssertionError('network')):
            for target, winner in ((3, 'proposal'), (1, 'mate')):
                report = evaluate(code, [{'target': target}], fixtures={'agents': [row]})
                self.assertTrue(report['fixtures']['passed'])
                self.assertEqual(report['value']['winner'], winner)
                self.assertEqual(report['value']['lineage']['proposal'], [3])
                self.assertEqual(len(report['value']['trials']), 4)

    def test_preflight_and_bad_proposals_fail_before_any_scoring(self):
        for body, proposed in [
            ('H.step(old,[5],[1],s,cut=0,index=0,delta=1,propose=p)', 0),
            ('H.step(old,[1],[1],s,cut=2,index=0,delta=1,propose=p)', 0),
            ('H.step(old,[1],[1],s,cut=0,index=-1,delta=1,propose=p)', 0),
            ('H.step(old,[1],[1],s,cut=0,index=1,delta=1,propose=p)', 0),
            ('H.step(old,[1],[1],s,cut=0,index=0,delta=true,propose=p)', 0),
            ('H.step(old,[1],[],s,cut=0,index=0,delta=1,propose=p)', 0),
            ('H.step(old,[1],range(17),s,cut=0,index=0,delta=1,propose=p)', 0),
            ('H.step(old,[1],[s],s,cut=0,index=0,delta=1,propose=p)', 0),
            ('H.step(old,[1],[1],s,cut=0,index=0,delta=1,propose=p)', 1),
        ]:
            with self.subTest(call=body):
                result = Evaluator().run(START + '''
                  var calls=0; var drafts=0;
                  fn s(c) { calls=calls+1; [1] }
                  async fn p(c) { drafts=drafts+1; [5] }
                  let error=try { await ''' + body + '''; false } catch e { true };
                  [error, calls, drafts]
                ''')
                self.assertEqual(result, [True, 0, proposed])

    def test_never_coerces_model_text_or_live_values(self):
        for value in ('"[3]"', '{genes:[3]}', '[]', '[null]', '[false]', '[2,1]', '[fn(x){x}]', 'null'):
            with self.subTest(value=value), self.assertRaises(LanguageError):
                Evaluator().run(START + '''
                  fn s(c) { [1] }
                  fn p(c) { ''' + value + ''' }
                  await H.step(old,[1],[1],s,cut=0,index=0,delta=1,propose=p)
                ''')

    def test_invalid_state_and_scores_never_return_a_generation(self):
        for call in ('H.create([],[],[])', 'H.create(range(17),range(17),range(17))',
                     'H.create([1],[1],[])', 'H.create([1],[2],[0])', 'H.create([1],[true],[2])',
                     'H.create([true],[0],[2])', 'H.cross(set(old,"generation",true),[0],0,0,0)',
                     'H.cross(set(old,"extra",true),[0],0,0,0)'):
            with self.subTest(call=call), self.assertRaises(LanguageError):
                Evaluator().run(START + call)
        for scores in ([], [True], [0, 1], [float('inf')], [float('nan')], [None], [0j]):
            with self.subTest(scores=scores), self.assertRaises(LanguageError):
                Evaluator().run(START + 'fn score(c) {input};await ' + GENERATION, {'input': scores})

    def test_prepared_cases_and_family_survive_native_mutations(self):
        ev = Evaluator()
        seen = []

        def propose(ctx):
            self.assertNotIn('cases', ctx)
            ctx['parent'][0] = 99
            ctx['lower'][0] = 12
            return [3]

        def score(ctx):
            seen.append((ctx['genes'][0], ctx['cases'][0]['target']))
            ctx['genes'][0] = 98
            ctx['cases'][0]['target'] = 0
            return [seen[-1][0]]

        result = ev.run(START + '''
          let cases = [{target:3}];
          let r = await H.step(old,[1],cases,score,cut=0,index=0,delta=1,propose=propose);
          [old.genes, cases, r.state.genes, r.lineage.parent, map(fn(t){t.genes},r.trials)]
        ''', {name: Native(name, fn, ev) for name, fn in [('propose', propose), ('score', score)]})
        self.assertEqual(sorted(seen), [(n, 3) for n in range(4)])
        self.assertEqual(result, [[0], [{'target': 3}], [3], [0], [[0], [1], [2], [3]]])

    def test_rejects_nested_and_borrowed_tasks(self):
        self.assertEqual(Evaluator().run(START + '''
          var calls=0;
          async fn inner() { calls=calls+1; [1] }
          async fn score(c) { inner() }
          let failed=try { await ''' + GENERATION + '''; false } catch e { true };
          [failed,calls]
        '''), [True, 0])
        self.assertEqual(Evaluator().run(START + '''
          async fn other() { await sleep(0.01); [2] }
          let outside=spawn(other());
          fn score(c) { outside }
          let error=try { await ''' + GENERATION + ''' } catch e { e.code };
          [error,task_info(outside).cancellationRequested,await outside]
        '''), ['task_group_error', False, [2]])

    def test_bad_score_interrupts_a_blocked_earlier_trial(self):
        code, waiters = Evaluator().run(START + '''
          let c = channel();
          async fn score(ctx) {
            if ctx.genes[0] == 0 { await channel_receive(c); [1] } else { [] }
          }
          let error = try { await ''' + GENERATION + ''' } catch e { e.code };
          [error,channel_info(c).waitingReceivers]
        ''')
        self.assertEqual([code, waiters], ['user_throw', 0])

    def test_failure_leaves_only_original_and_drains_owned_tasks(self):
        ev = Evaluator()
        result = ev.run(START + '''
          let c = channel();
          async fn score(ctx) {
            if ctx.genes[0]==0 { await channel_receive(c); throw "declined" }
            else { await channel_send(c,0); [0] }
          }
          let error = try { await ''' + GENERATION + ''' } catch e { e.value };
          [error,old.genes,old.generation,channel_info(c).waitingSenders]
        ''')
        self.assertEqual(result, ['declined', [0], 0, 0])
        self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))


if __name__ == '__main__':
    unittest.main()
