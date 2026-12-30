"""One module bank across native Bots, snapshots and project revisions."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, Framework, RunFailed, Settings, compile_executable
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from tests.test_consolidation import PROBES, REVIEW
from tests.test_plasticity import IMPORT, bank, route
from tests.test_plasticity_runtime import CAPS


DEMO = example_path('compact').read_text(encoding='utf-8')
SAVE = IMPORT + 'await P.consolidate("bank",input.revision,input.probes,input.review)'


def snapshot():
    state = bank((1,-1), (1,0), (0,1))
    return dict(state, routes=dict(diff=route(0), x=route(1), blend=route(1,2)))


class RuntimeTests(unittest.TestCase):
    def test_existing_closure_keeps_its_indices_and_new_policy_uses_rewired_function(self):
        program = IMPORT + '''
            import "std/cognition" as C;
            let old = P.readout(input.state,["diff","x","blend"]);
            let result = P.compact(input.state,input.probes,input.review);
            fn other(x) { throw "unexpected branch" }
            let send = C.bind(C.create("inherit"),{fresh:other,observe:other,
                              inherit:P.compile(result.state,"diff")});
            let report = await send({ready:true},[5,2]);
            [old([5,2]),report.output]
        '''
        args = dict(state=snapshot(), probes=PROBES, review=REVIEW)
        evidence, value = Evaluator().run(program, {'input':args})
        self.assertEqual(evidence,dict(active=[0,1,2],outputs=dict(diff=3,x=5,blend=7)))
        self.assertEqual(value,3)

    def test_ide_source_graph_and_executable_share_the_bot_decision(self):
        self.assertFalse(analyze(DEMO)['diagnostics'])
        for name, args in [('compact',['state','probes','review','requireSpan']),
                           ('consolidate',['key','expected','probes','review'])]:
            hints = analyze(IMPORT+'P.'+name+'(')['signatureHelp']['parameters']
            self.assertEqual([p['name'] for p in hints],args)
        image = compile_executable(format_source(DEMO))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('demo',source=DEMO,capabilities=[])
            for request, status, count in [(None,'achieved',2), ('reject','exhausted',3)]:
                handle = app.start_executable('demo',1,image,request)
                result = handle.result(45)
                self.assertEqual(sum(e['type']=='bot.result.committed' for e in handle.watch()),1)
                self.assertEqual((result['bot'],result['after'],result['reviewed']),(status,count,6))
                self.assertEqual(result['result']['outputs'],dict(diff=3,x=5,blend=7))
                for mode in ('source','graph'):
                    self.assertEqual(app.start('demo',1,request,mode=mode).result(45),result)

    def test_capacity_then_rejection_restart_compaction_restart_new_task(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/'project.db')
            def run(request):
                return app.start('demo',1,request,mode='source').result(45)
            with Framework(path,settings=Settings(':memory:')) as app:
                app.create_project('demo',source=DEMO,capabilities=CAPS)
                for i in range(3):
                    self.assertEqual(run(i)['revision'],i+1)
                original = run('status')
                self.assertEqual(original['modules'],3)
                self.assertEqual(run('full')['reason'],'capacity')
                self.assertEqual(run('mislead')['reason'],'review')
                self.assertEqual(run('status'),original)
            with Framework(path,settings=Settings(':memory:')) as app:
                result = run(3)
                self.assertEqual((result['status'],result['revision'],result['released']),('stored',4,1))
                self.assertEqual(run(3),dict(status='conflict',revision=4))
                updated = run('status')
                self.assertEqual(updated['result']['outputs'],original['result']['outputs'])
                self.assertEqual((updated['generation'],updated['modules']),(3,2))
            with Framework(path,settings=Settings(':memory:')) as app:
                self.assertEqual(run('status'),updated)
                self.assertEqual(run(4)['operation'],'residual')
                final = run('status')
                self.assertEqual((final['revision'],final['generation'],final['modules']),(5,4,3))
                self.assertEqual(final['result']['outputs'],dict(diff=3,x=5,blend=7,heavy=9))


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.app = Framework(settings=Settings(':memory:'))
        self.addCleanup(self.app.close)
        self.app.create_project('demo',source=SAVE,capabilities=CAPS)
        self.store = self.app._store

    def save(self, revision=1, probes=PROBES, review=REVIEW, project='demo'):
        data = dict(revision=revision,probes=probes,review=review)
        return self.app.start(project,1,data,mode='source').result(45)

    def test_conflict_before_and_during_publication_cannot_overwrite_newer_bank(self):
        self.store.memory_put('demo','bank',snapshot())
        newer = bank((1,0))
        exchange = self.store.memory_compare_exchange
        def race(project_id, key, revision, value):
            self.store.memory_put(project_id,key,newer)
            return exchange(project_id,key,revision,value)
        with patch.object(self.store,'memory_compare_exchange',side_effect=race) as cas:
            self.assertEqual(self.save(0),dict(status='conflict',revision=1))
            self.assertEqual(self.save(),dict(status='conflict',revision=2))
            self.assertEqual(self.save(),dict(status='conflict',revision=2))
            cas.assert_called_once()
        self.assertEqual(self.store.memory_get('demo','bank'),newer)
        retained = self.save(2)
        self.assertEqual((retained['reason'],retained['revision']),('unchanged',2))

    def test_coverage_guard_is_mandatory_on_storage_and_failures_never_publish(self):
        with self.assertRaises(RunFailed):
            self.save(0)
        self.store.memory_put('demo','bank',snapshot())
        with patch.object(self.store,'memory_compare_exchange',side_effect=AssertionError) as cas:
            for review, reason in [([[4,0]],'coverage'),(REVIEW,'review')]:
                result = self.save(1,[[3,0],[-3,0]],review)
                self.assertEqual((result['status'],result['reason'],result['revision']),('retained',reason,1))
            with self.assertRaises(RunFailed):
                self.save(1,PROBES,PROBES)
            cas.assert_not_called()
        self.assertEqual(self.store.memory_get('demo','bank'),snapshot())
        self.app.create_project('reader',source=SAVE,capabilities=CAPS[:1])
        self.store.memory_put('reader','bank',snapshot())
        with self.assertRaisesRegex(RunFailed,'memory.compare_exchange'):
            self.save(project='reader')
        self.assertEqual(self.store.memory_get('reader','bank'),snapshot())
