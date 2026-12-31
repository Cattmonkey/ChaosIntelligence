"""Exercise the same discovery policy across executable, Bot, Process and CAS."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from chaos import Evaluator, Final, Framework, ProviderSpec, Registry, Settings, compile_executable
from chaos.example_cli import example_path
from chaos.ide_language import analyze, format_source
from tests.test_discovery_runtime import IMPORT
from tests.test_plasticity_runtime import CAPS
from tests.test_process_integration import definition, wait_for


EXAMPLE = example_path('invent').read_text(encoding='utf-8')


class InventionTests(unittest.TestCase):
    def test_example_and_editor_agree_across_backends(self):
        self.assertFalse(analyze(EXAMPLE)['diagnostics'])
        params = analyze(IMPORT+'D.step(')['signatureHelp']['parameters']
        self.assertEqual([p['name'] for p in params], ['state','observe','examine','budget','limit'])
        image = compile_executable(format_source(EXAMPLE))
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p', source=EXAMPLE, capabilities=[])
            for mode, reason, y in [(None,'accepted',-12),('short','quiet',None),('reject','holdout',None)]:
                h = app.start_executable('p',1,image,mode)
                r = h.result(45)
                self.assertEqual((r['reason'], r['prediction']), (reason,y))
                self.assertEqual(sum(e['type']=='bot.result.committed' for e in h.watch()), 1)
                for backend in ('source','graph'):
                    self.assertEqual(app.start('p',1,mode,mode=backend).result(45), r)

    def test_process_restarts_and_uses_agents_only_when_needed(self):
        readings, exams = [], []
        def observe(request, context):
            x = request.input
            readings.append(x)
            return Final(dict(sensor=x[1]*x[2]))
        def examine(request, context):
            exams.append(request.input)
            return Final([dict(x=[7,4,3],y=12)])
        registry = Registry()
        registry.register_provider(ProviderSpec('local.measure',observe))
        registry.register_provider(ProviderSpec('local.exam',examine))
        src = IMPORT + '''
            agent sense { provider:"local.measure", tools:[] }
            agent exam { provider:"local.exam", tools:[] }
            let step = D.controller(sense,exam,budget=1);
            export {step};
        '''
        with tempfile.TemporaryDirectory() as d:
            def connect():
                return Framework(str(Path(d)/'state.db'), settings=Settings(':memory:'), registry=registry)
            def send(turn):
                app.send_process('p','dot',True,message_id='read'+str(turn))
                return wait_for(app,predicate=lambda p:p['turn']==turn,timeout=35)
            with connect() as app:
                app.create_project('p',source='throw "bootstrap"',files={'dot.chaos':src},
                                   capabilities=['process.manage'])
                app.create_process('p',1,'dot',definition(),state=Evaluator().run(IMPORT+'D.create(3)'))
                self.assertEqual(wait_for(app,timeout=25)['output']['reason'],'waiting')
                self.assertFalse(readings)
                self.assertEqual(send(2)['output']['reason'],'quiet')
                self.assertEqual(send(3)['state']['misses'],2)
                self.assertFalse(exams)
            with connect() as app:
                event = send(4)
                self.assertEqual(event['output']['reason'], 'accepted')
                self.assertEqual(event['state']['adoptedAt'], 3)
                self.assertEqual(event['state']['order'][0], [1,2])
                self.assertEqual(event['state']['misses'], 0)
            self.assertEqual((len(readings),exams), (15,['sensor']))

    def test_race_discards_candidate_and_stale_revision_makes_no_calls(self):
        src = IMPORT + '''
            fn observe(x) {
              if input { throw "unexpected observation" } else { {value:x[0]*x[1]} }
            }
            fn examine(name) { [{x:[-2,3],y:-6}] }
            await D.revise("instrument",0,observe,examine,initial=D.create(2))
        '''
        with Framework(settings=Settings(':memory:')) as app:
            app.create_project('p',source=src,capabilities=CAPS)
            store = app._store
            winner = Evaluator().run(IMPORT+'D.create(3)')
            exchange = store.memory_compare_exchange
            def race(project,key,revision,data):
                self.assertEqual(data['adoptedAt'],1)
                store.memory_put(project,key,winner)
                return exchange(project,key,revision,data)
            with patch.object(store,'memory_compare_exchange',side_effect=race) as save:
                for stale in (False,True):
                    r = app.start('p',1,stale,mode='source').result(45)
                    self.assertEqual(r,dict(status='conflict',revision=1))
                save.assert_called_once()
            self.assertEqual(store.memory_get('p','instrument'),winner)

    def test_memory_stores_negative_evidence_and_reopens_last_function(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d)/'state.db')
            with Framework(path,settings=Settings(':memory:')) as app:
                app.create_project('p',source=EXAMPLE,capabilities=CAPS)
                for rev in (0,1):
                    r = app.start('p',1,rev,mode='source').result(45)
                    self.assertEqual((r['revision'],r['reason']), (rev+1,'quiet'))
            with Framework(path,settings=Settings(':memory:')) as app:
                r = app.start('p',1,2,mode='graph').result(45)
                self.assertEqual((r['prediction'],r['probes']), (-12,[[1,2]]))
                saved = app._store.memory_get('p','lab.probes.v1')
                self.assertEqual(set(saved), {'schema','turn','adoptedAt','misses','order','width','bank'})
                self.assertEqual(saved['turn'],3)
                read = 'import "std/plasticity" as P; P.compile(input.bank,"signal")([0,-3,5])'
                self.assertEqual(Evaluator().run(read, {'input':saved}),-15)
