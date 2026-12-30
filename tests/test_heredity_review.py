"""Compare a complete policy before admitting it into long-term state."""
import unittest

from chaos import Evaluator, compile_executable, load_executable
from chaos.ide_language import analyze
from chaos.language import Native


IMPORT = 'import "std/heredity" as H;\n'


class HeredityReviewTests(unittest.TestCase):
    def test_admit_only_strict_dominance_and_name_every_changed_case(self):
        source = IMPORT + '''
          fn score(c) { map(fn(i) { c.policy.results[i] }, c.cases) }
          await H.review({results:[1,2,3]}, {results:input}, [0,1,2], score)
        '''
        for scores, accepted, improved, regressed in [
            ([1, 3, 4], True, [1, 2], []),
            ([1, 2, 3], False, [], []),
            ([0, 20, 2], False, [1], [0, 2]),
            ([0, 1, 2], False, [], [0, 1, 2]),
        ]:
            with self.subTest(scores=scores):
                actual = Evaluator().run(source, {'input': scores})
                self.assertEqual(actual, dict(
                    state=dict(results=scores if accepted else [1, 2, 3]),
                    accepted=accepted, before=[1, 2, 3], after=scores,
                    improved=improved, regressed=regressed))

    def test_review_the_full_q_learner_in_source_and_compiled_image(self):
        source = IMPORT + '''
          import "std/neural" as N;
          import "std/reinforce" as Q;
          let q = Q.create([N.dense([[0,0]], [0])], rate=0.5, sync=1);
          let next = Q.learn(q, [0], [1], 1, [], [], true).learner;
          fn score(c) {
            map(fn(t) { -abs(t.reward - Q.value(c.policy,[0],[t.action])) }, c.cases)
          }
          let r = await H.review(q, next, [{action:-1,reward:0},{action:1,reward:1}], score);
          [r.accepted, r.before, r.after, r.improved, r.state == next, q.steps]
        '''
        self.assertEqual(analyze(source)['diagnostics'], [])
        signature = analyze(IMPORT + 'H.review(')['signatureHelp']
        self.assertEqual([p['name'] for p in signature['parameters']],
                         ['current', 'candidate', 'cases', 'score'])
        for code in (source, load_executable(compile_executable(source))):
            self.assertEqual(Evaluator().run(code), [True, [0, -1], [0, 0], [1], True, 0])

    def test_review_is_cold_and_identical_inputs_cannot_win_by_resampling(self):
        answer = Evaluator().run(IMPORT + '''
          var calls = 0;
          fn score(c) { calls = calls + 1; [calls] }
          let job = H.review({a:1,b:2}, {b:2,a:1}, [null], score);
          let started = calls;
          let r = await job;
          [started, calls, r.before, r.after, r.accepted]
        ''')
        self.assertEqual(answer, [0, 1, [1], [1], False])

    def test_both_scores_can_rendezvous_and_equal_scores_retain_original(self):
        answer = Evaluator().run(IMPORT + '''
          let c = channel();
          async fn score(ctx) {
            if ctx.policy == null { await channel_receive(c) } else { await channel_send(c,1) };
            [1]
          }
          let r = await H.review(null, "different", [null], score);
          [r.state, r.accepted, r.regressed, r.improved]
        ''')
        self.assertEqual(answer, [None, False, [], []])

    def test_policies_are_not_combined_in_a_single_json_request(self):
        ev = Evaluator()
        seen = []

        def score(ctx):
            self.assertEqual(set(ctx), {'policy', 'cases'})
            n = ctx['policy']['point'][0]
            seen.append((n, ctx['cases'][0]['value']))
            ctx['policy']['point'][0] = -10
            ctx['cases'][0]['value'] = -10
            return [n]

        answer = ev.run(IMPORT + '''
          let cases = [{value:4}];
          let old = {point:[1], padding:input};
          let new = {point:[2], padding:input};
          let r = await H.review(old, new, cases, score);
          [old.point, new.point, cases, r.state.point, length(r.state.padding)]
        ''', {'score': Native('score', score, ev), 'input': 'x' * 23000})
        self.assertEqual(sorted(seen), [(1, 4), (2, 4)])
        self.assertEqual(answer, [[1], [2], [{'value': 4}], [2], 23000])

    def test_preflight_rejects_all_bad_requests_before_scoring(self):
        for candidate, cases in (('1', '[]'), ('1', 'range(17)'), ('1', '[score]'),
                                 ('score', '[1]'), ('input', '[1]')):
            with self.subTest(candidate=candidate, cases=cases):
                result = Evaluator().run(IMPORT + '''
                  var calls = 0;
                  fn score(c) { calls = calls + 1; [1] }
                  let failed = try { await H.review(0, ''' + candidate + ',' + cases + ''',score); false }
                               catch e { true };
                  [failed,calls]
                ''', {'input': 'x' * 39998})
                self.assertEqual(result, [True, 0])

    def test_invalid_scores_abort_even_if_the_other_worker_is_blocked(self):
        for scores in ([], [1, 2], ['1'], [True], [None], [float('inf')], [float('nan')]):
            ev = Evaluator()
            with self.subTest(scores=scores):
                error, waiters = ev.run(IMPORT + '''
                  let c = channel();
                  async fn score(ctx) {
                    if ctx.policy == 0 {
                      await channel_receive(c); [1]
                    } else {
                      while channel_info(c).waitingReceivers < 1 { await sleep(0.001) };
                      result()
                    }
                  }
                  let error = try { await H.review(0, 1, [42], score); null } catch e { e.code };
                  [error, channel_info(c).waitingReceivers]
                ''', {'result': Native('result', lambda: scores, ev)})
                self.assertIn(error, ('user_throw', 'runtime_error', 'process_error'))
                self.assertEqual(waiters, 0)
                self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_cancelling_the_review_drains_scoring_before_caller_continues(self):
        answer = Evaluator().run(IMPORT + '''
          let c = channel();
          async fn score(ctx) { await channel_receive(c); [1] }
          let job = spawn(H.review(0, 1, [0], score));
          while channel_info(c).waitingReceivers < 2 { await sleep(0.001) };
          cancel(job);
          while task_info(job).state != "cancelled" { await sleep(0.001) };
          channel_info(c).waitingReceivers
        ''')
        self.assertEqual(answer, 0)


if __name__ == '__main__':
    unittest.main()
