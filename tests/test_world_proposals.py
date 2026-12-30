"""Concurrent proposals share one checked rollout and scoring protocol."""
from pathlib import Path
import unittest
from unittest.mock import patch

from chaos import Evaluator, LanguageError, Settings, compile_executable, load_executable
from chaos.evaluation import evaluate
from chaos.harness import NativeHarness
from chaos.ide_language import analyze


DEMO = (Path(__file__).resolve().parents[1] / 'examples/feedback/agent-world.chaos').read_text()
START = '''
import "std/world" as W;
import "std/dynamics" as D;
let m = D.create(1,1);
let t = {id:["test",0,1], state:[1], executed:[0], nextState:[1], terminal:false, reward:0};
fn score(p) { 0 }
'''


class ProposalTests(unittest.TestCase):
    def test_language_service_includes_async_proposals_and_limits(self):
        prefix = 'import "std/world" as W; W.'
        self.assertEqual({item['label'] for item in analyze(prefix)['completions']},
                         {'plan', 'propose', 'recover', 'adopt'})
        help_ = analyze(prefix + 'propose(')['signatureHelp']
        self.assertEqual([param['name'] for param in help_['parameters']],
                         ['models', 'sample', 'workers', 'horizon', 'cost', 'maxError', 'maxSpread', 'channels'])

    def test_cold_and_observation_gate_precedes_requests(self):
        actual = Evaluator().run(START + '''
          var calls = 0;
          fn worker(c) { calls = calls + 1; [[1]] }
          fn job(sample) { W.propose([m],sample,[worker],1,score,maxError=0,maxSpread=0) }
          let task = job(t);
          let drift = await job(set(t,"nextState",[2]));
          let done = await job(set(t,"terminal",true));
          let before = calls;
          let ready = await task;
          [before,calls,drift.status,done.status,ready.action]
        ''')
        self.assertEqual(actual, [0, 1, 'drift', 'terminal', [1]])

    def test_rendezvous_and_tie_use_declaration_order(self):
        actual = Evaluator().run(START + '''
          let ch = channel();
          async fn first(brief) { await channel_receive(ch); [[-1]] }
          async fn last(brief) { await channel_send(ch,1); [[1]] }
          let p = await W.propose([m],t,[first,last],1,score,maxError=0,maxSpread=0);
          let ref = W.plan([m],t,[[[-1]],[[1]]],score,maxError=0,maxSpread=0);
          [p == ref,p.action]
        ''')
        self.assertEqual(actual, [True, [-1]])

    def test_failed_validation_drains_the_waiting_peer(self):
        ev = Evaluator()
        result = ev.run(START + '''
          let channelA = channel();
          async fn waitForPeer(c) { await channel_receive(channelA); [[0]] }
          async fn invalid(c) {
            while channel_info(channelA).waitingReceivers < 1 { await sleep(0.001) };
            [[false]]
          }
          let code = try {
            await W.propose([m],t,[waitForPeer,invalid],1,score,maxError=0,maxSpread=0);
            null
          } catch e { e.code };
          [code,channel_info(channelA).waitingReceivers]
        ''')
        self.assertEqual(result, ['user_throw', 0])
        self.assertTrue(all(g.state == 'closed' for g in ev.suspension.groups))

    def test_agent_receives_no_weights_and_cannot_override_scores(self):
        definition = {'kind':'agent', 'name':'navigator', 'config':{
            'provider':'model', 'role':'planner', 'route':'world-navigator',
            'tools':[], 'maxSteps':1,
            'prompt':'为一维小车选择两步动作以接近目标。每步移动量等于动作值。仅输出由两个单元素数组组成的 JSON 数组，每步从 moves 选择。'}}
        brief = dict(start=[0], target=2, moves=[[-1],[0],[1]])

        def model(reply):
            fixture = {'definition':definition, 'input':brief, 'actions':[{'final':reply}]}
            result = evaluate(DEMO, {'useModel':True}, fixtures={'agents':[fixture]})
            self.assertTrue(result['fixtures']['passed'])
            return result['value']

        self.assertEqual(analyze(DEMO)['diagnostics'], [])
        with patch.object(Settings, 'resolve', side_effect=AssertionError('Live request')), \
             patch.object(NativeHarness, '_client', side_effect=AssertionError('Live client')):
            offline = evaluate(DEMO, None, fixtures={})['value']
            self.assertEqual(offline, dict(useModel=False, status='ready', scores=[1,0],
                                           chosen=1, firstAction=[1]))
            image = load_executable(compile_executable(DEMO))
            self.assertEqual(Evaluator().run(image, {'input':None}), offline)
            self.assertEqual(model('[[1],[1]]'), dict(offline, useModel=True))
            self.assertEqual(model('[[-1],[0]]'), dict(useModel=True, status='ready',
                             scores=[1,3], chosen=0, firstAction=[0]))
            for reply in ('[[1]]','[[1],[2]]','[[true],[1]]','fn f(){1}', '{"score":-1}'):
                with self.subTest(reply=reply), self.assertRaises(LanguageError):
                    model(reply)


if __name__ == '__main__':
    unittest.main()
