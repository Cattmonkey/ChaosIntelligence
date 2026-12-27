"""Causal, software-only readout training on a fresh holdout trajectory."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from chaos import Evaluator, LanguageError
from chaos.executable_image import compile_executable, load_executable
from chaos.ide_language import analyze


ROOT = Path(__file__).resolve().parents[1]
ENTRY = 'online-readout.chaos'
FILES = {name: (ROOT / 'examples' / 'feedback' / name).read_text(encoding='utf-8')
         for name in (ENTRY, 'readout.chaos')}
TRACE = '''
    import "readout.chaos" as R;
    var calls = [];
    fn observe(i) {
        calls = append(calls, ["read", i]);
        input.samples[i]
    }
    fn backend(v, x) {
        calls = append(calls, ["features", v, x]);
        [x, v[0]]
    }
    let stream = R.frames(backend, observe, 2, [2, -1], input.train);
    let before = calls;
    let first = (await anext(stream)).value;
    let prefix = calls;
    let rest = await acollect(stream);
    {first:first, rest:rest, before:before, prefix:prefix, calls:calls}
'''


def trace(samples, train=True):
    return Evaluator().run(TRACE, {'input': dict(samples=samples, train=train)}, files=FILES)


class FeedbackReadout(unittest.TestCase):
    def test_demo_matches_cli_image_and_independent_holdout_calculation(self):
        for name, source in FILES.items():
            self.assertEqual(analyze(source, file=name, files=FILES, entry=ENTRY)['diagnostics'], [])
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'chaos', 'run', 'examples/feedback/' + ENTRY,
             '--config', ':memory:'],
            cwd=ROOT, text=True, capture_output=True, timeout=30, check=True,
        )
        demo = json.loads(result.stdout)
        self.assertEqual(Evaluator().run(FILES[ENTRY], files=FILES, entry=ENTRY), demo)
        image = compile_executable(FILES[ENTRY], files=FILES, entry=ENTRY)
        self.assertEqual(Evaluator().run(load_executable(image)), demo)
        train, test = demo['training'], demo['holdout']
        self.assertEqual((train['count'], test['count']), (10, 6))
        self.assertEqual(train['weights'], test['weights'])
        # The exact predictor in this delay basis has weights (1.2 + 1/3, -4/3).
        a, b = train['weights']
        self.assertAlmostEqual(a, 1.2 + 1/3, delta=0.01)
        self.assertAlmostEqual(b, -4/3, delta=0.01)
        previous, current = 0.25, -0.5
        errors, baseline = [], []
        for _ in range(test['count']):
            predicted = (a + 0.25*b)*current + 0.75*b*previous
            target = 1.2*current - previous
            errors.append((target - predicted)**2)
            baseline.append((target - current)**2)
            previous, current = current, target
        self.assertAlmostEqual(test['mse'], sum(errors) / len(errors), places=14)
        self.assertAlmostEqual(test['persistenceMse'], sum(baseline) / len(baseline), places=14)
        self.assertLess(test['mse'], test['persistenceMse'])

    def test_lazy_observations_and_new_backend_never_read_ahead(self):
        rows = trace([1, 3, 8, 4])
        self.assertEqual(rows['before'], [])
        self.assertEqual(rows['prefix'], [
            ['read', 0], ['features', [0, 0], 1],
            ['read', 1], ['features', [1, 0], 3], ['read', 2],
        ])
        self.assertEqual(rows['calls'], rows['prefix'] + [['features', [3, 1], 8], ['read', 3]])
        first = rows['first']
        self.assertEqual(first['output'], dict(prediction=5, target=8, persistence=3))
        gain = 0.9 * (8 - 5) / 10.001
        a, b = first['state']['weights']
        self.assertAlmostEqual(a, 2 + gain*3)
        self.assertAlmostEqual(b, -1 + gain)
        self.assertAlmostEqual(rows['rest'][0]['output']['prediction'], 8*a + 3*b)
        self.assertTrue(rows['rest'][0]['done'])

    def test_changes_in_the_future_cannot_change_a_prediction(self):
        reference = trace([1, 3, 8, 4])
        changed = trace([1, 3, 8, -100])
        self.assertEqual(reference['first'], changed['first'])
        self.assertEqual(reference['rest'][0]['output']['prediction'],
                         changed['rest'][0]['output']['prediction'])
        self.assertNotEqual(reference['rest'][0]['state']['weights'],
                            changed['rest'][0]['state']['weights'])
        self.assertEqual(reference['first']['output']['prediction'],
                         trace([1, 3, -100, 4])['first']['output']['prediction'])

    def test_holdout_freezes_every_update_but_not_the_reservoir(self):
        rows = trace([1, 3, 8, 4], train=False)
        frames = [rows['first'], *rows['rest']]
        self.assertEqual([f['state']['weights'] for f in frames], [[2, -1], [2, -1]])
        self.assertEqual([f['state']['features'] for f in frames], [[3, 1], [8, 3]])
        self.assertEqual([f['output']['prediction'] for f in frames], [5, 13])

    def test_zero_features_are_stable_and_bad_inputs_fail(self):
        self.assertEqual(trace([0, 0, 1, 2])['first']['state']['weights'], [2, -1])
        for backend, count in [('[x]', 1), ('[x, true]', 1), ('[x, x]', 0)]:
            source = '''
                import "readout.chaos" as R;
                await R.score(R.frames(fn(v,x){%s}, fn(i){i}, %d, [0,0], true))
            ''' % (backend, count)
            with self.subTest(backend=backend, count=count), self.assertRaises(LanguageError):
                Evaluator().run(source, files=FILES)
