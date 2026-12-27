"""Project dialects can evolve under fixed, executable evidence."""
from pathlib import Path
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from chaos import Evaluator, Final, Framework, LanguageError, ProviderSpec, Registry, Settings
from chaos.draft_refinement import refine_draft
from chaos.framework import RunFailed
from chaos.ide_language import analyze, format_source
from chaos.modules import ProgramBundle
from chaos.program_values import canonical_hash

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / 'examples' / 'learning-language'
FILES = {path.name: path.read_text(encoding='utf-8') for path in DEMO.glob('*.chaos')}
IMPORT = 'import "std/feedback" as F;'
DRIVER = IMPORT + '''
    agent author { provider: "app.author", tools: [] }
    let p = program_from(input.definition);
    let r = await F.refine(p, input.file, author, input.cases, input.limit);
    {passed:r.passed, history:r.history, report:r.report, original:r.baseline,
     candidate:if r.passed { program_info(r.candidate) } else { type_of(r.candidate) }}
'''


def package(source='0'):
    return {
        'kind': 'program', 'entry': 'test.chaos',
        'files': {
            'test.chaos': 'import "work.chaos" as W; W.answer(input)',
            'work.chaos': 'fn answer(x){' + source + '} export {answer}',
            'private.chaos': 'let hidden="not part of the proposal";',
        },
        'languageVersions': {'work.chaos': 2, 'test.chaos': 2, 'private.chaos': 1},
    }


def exercise(definition=None, limit=4):
    return {'definition': definition or package(), 'file': 'work.chaos', 'limit': limit,
            'cases': [{'input': x, 'expect': 2*x} for x in [0, 1, 2]]}


class RefinementTests(unittest.TestCase):
    def test_exact_source_edit_preserves_dialect_and_rejects_ambiguous_operations(self):
        definition = package()
        text = '// keep this comment and whitespace\n  42\n'
        result = Framework.evaluate('''
          let base = program_from(input);
          let changed = program_edit(base, "private.chaos", [{op:"replace_source",source:text}]);
          [program_info(base), program_info(changed)]
        ''', bindings={'input': definition, 'text': text})
        self.assertEqual(result[0], definition)
        self.assertEqual(result[1], {**definition, 'files': {**definition['files'], 'private.chaos': text}})
        valid = {'op': 'replace_source', 'source': '42'}
        for path, operations in [('absent.chaos', [valid]), ('test.chaos', [valid, valid]),
                                 ('test.chaos', [dict(valid, extra=True)]),
                                 ('test.chaos', [dict(valid, source=42)]),
                                 ('test.chaos', [dict(valid, source='fn broken(')])]:
            with self.subTest(path=path, operations=operations), self.assertRaises(LanguageError):
                Framework.evaluate('program_edit(program_from(input), path, ops)',
                                   bindings={'input': definition, 'path': path, 'ops': operations})

    def test_editor_keeps_large_bundles_and_candidate_batches_out_of_generic_json_bindings(self):
        definition = package()
        for index in range(3):
            path = f'module{index}.chaos'
            definition['files'][path] = '//' + 'a' * 90000
            definition['languageVersions'][path] = 2
        source = 'fn answer(x){2*x} export {answer} //' + 'b' * 90000
        report, selected = refine_draft(
            definition['files'], definition['entry'], definition['languageVersions'],
            {'path': 'work.chaos', 'proposals': [source] * 3, 'cases': exercise()['cases']},
            check=lambda: None, clean=lambda x: x, capabilities=[], tool_descriptors={})
        self.assertTrue(report['passed'])
        self.assertEqual(len(report['history']), 1)
        self.assertEqual(selected, source)

    def project(self, *, demo=False, proposals=(), capabilities=()):
        self.requests = []
        pending = iter(proposals)

        def propose(request, ctx):
            self.requests.append(request.input)
            return Final(next(pending))

        registry = Registry()
        registry.register_provider(ProviderSpec('app.author', propose))
        app = Framework(settings=Settings(':memory:'), registry=registry)
        self.addCleanup(app.close)
        app.create_project('demo', source=FILES['main.chaos'] if demo else DRIVER,
                           files=FILES if demo else {}, capabilities=list(capabilities))
        return app

    def test_dialect_adoption_changes_next_run_preserving_old_macro_and_project_history(self):
        app = self.project(demo=True, capabilities=['program.adopt'])
        old = app.program_snapshot('demo')
        preview = app.start('demo', 1, None, mode='source').result()
        self.assertIsNone(preview['receipt'])
        self.assertEqual(app.program_snapshot('demo'), old)
        self.assertEqual([t['failed'] for t in preview['attempts']], [[0, 1, 2], []])
        self.assertEqual(preview['before'], {'total': 14, 'evaluations': 1})
        self.assertEqual(preview['after'], {'total': 42, 'evaluations': 1})
        adopted = app.start('demo', 1, 'adopt', mode='source').result()
        self.assertEqual(adopted['active'], preview['before'])
        self.assertEqual(adopted['receipt']['testCount'], 3)
        self.assertEqual(adopted['receipt']['definitionHash'], preview['attempts'][-1]['definitionHash'])
        self.assertEqual(app.program_revision('demo', 1)['definition'], old['definition'])
        latest = app.program_snapshot('demo')
        self.assertEqual(latest['definition']['files'], {**FILES, 'dialect.chaos': preview['source']})
        self.assertEqual(app.start('demo', 2, 19, mode='source').result(), {'total': 57, 'evaluations': 1})
        unchanged = app.start('demo', 2, 'adopt', mode='source').result()
        self.assertEqual(unchanged['attempts'], [])
        self.assertIsNone(unchanged['receipt'])
        self.assertEqual(app.program_snapshot('demo'), latest)

    def test_adoption_needs_existing_authority(self):
        app = self.project(demo=True)
        with self.assertRaisesRegex(RunFailed, 'program.adopt'):
            app.start('demo', 1, 'adopt', mode='source').result()
        self.assertEqual(app.get_project('demo')['version'], 1)

    def test_agent_repairs_syntax_and_regression_cannot_replace_better_parent(self):
        partial = package('if x == 1 {2} else {0}')['files']['work.chaos']
        regressed = package('if x == 2 {4} else {0}')['files']['work.chaos']
        final = package('x*2')['files']['work.chaos']
        app = self.project(proposals=['fn broken(', partial, regressed, final])
        payload = exercise()
        result = app.start('demo', 1, payload, mode='source').result()
        self.assertTrue(result['passed'])
        self.assertEqual(result['candidate'], package('x*2'))
        self.assertEqual(result['report']['definitionHash'], canonical_hash(result['candidate']))
        self.assertEqual(result['report']['casesHash'], result['original']['casesHash'])
        self.assertEqual([t['accepted'] for t in result['history']], [False, True, False, True])
        self.assertEqual([t['failed'] for t in result['history']], [None, [2], [1], []])
        seen = self.requests
        self.assertEqual(len(seen), 4)
        self.assertEqual([request['turn'] for request in seen], [1, 2, 3, 4])
        self.assertTrue(seen[1]['previous']['error'])
        self.assertEqual(seen[3]['source'], partial)
        self.assertEqual(seen[3]['failed'], [2])
        for request in seen:
            self.assertEqual(set(request), {'turn', 'module', 'source', 'failed', 'previous'})
            self.assertNotIn('not part of the proposal', str(request))
            self.assertNotIn('expect', str(request))

    def test_smaller_failure_count_still_cannot_break_a_passing_case(self):
        regressed = package('if x == 0 {1} else {2*x}')['files']['work.chaos']
        app = self.project(proposals=[regressed])
        result = app.start('demo', 1, exercise(limit=1), mode='source').result()
        self.assertEqual(result['history'][0]['failed'], [0])
        self.assertFalse(result['history'][0]['accepted'])
        self.assertEqual(result['report'], result['original'])
        self.assertEqual(result['candidate'], 'Null')

    def test_no_proposals_without_need_or_fuel(self):
        app = self.project()
        for payload, passed in [(exercise(package('2*x')), True), (exercise(limit=0), False)]:
            result = app.start('demo', 1, payload, mode='source').result()
            self.assertEqual(result['passed'], passed)
            self.assertEqual(result['candidate'], payload['definition'] if passed else 'Null')
            self.assertEqual(result['history'], [])
        self.assertEqual(self.requests, [])

    def test_invalid_target_or_cases_cannot_start_author(self):
        app = self.project()
        for change in [{'limit': -1}, {'limit': 17}, {'file': 'missing.chaos'},
                       {'file': 'test.chaos'}, {'cases': []},
                       {'cases': [{'input': 1, 'expect': 1, 'entry': 'work.chaos'}]}]:
            with self.subTest(change=change), self.assertRaises(RunFailed):
                app.start('demo', 1, {**exercise(), **change}, mode='source').result()
        self.assertEqual(self.requests, [])

    def test_no_candidate_on_exhaustion_or_untrusted_effect(self):
        app = self.project(proposals=[package('tool("memory.put", x)')['files']['work.chaos']])
        result = app.start('demo', 1, exercise(limit=1), mode='source').result()
        self.assertFalse(result['passed'])
        self.assertEqual(result['candidate'], 'Null')
        self.assertEqual(result['history'][0]['failed'], [0, 1, 2])
        self.assertEqual(result['original'], result['report'])

    def test_looping_candidate_cannot_catch_the_resource_limit_and_retry(self):
        app = self.project(proposals=[package('while true { null }')['files']['work.chaos']])
        with self.assertRaises(RunFailed):
            app.start('demo', 1, exercise(), mode='source').result()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(app.get_project('demo')['version'], 1)

    def test_identical_entry_cases_reuse_code_but_reset_bindings(self):
        app = self.project()
        definition = package()
        definition['files']['test.chaos'] = 'var n=0; n=n+1; n'
        definition['files']['another.chaos'] = 'var n=0; n=n+2; n'
        definition['languageVersions']['another.chaos'] = 2
        payload = exercise(definition)
        payload['cases'] = [{'input': 0, 'expect': 1}]*2 + [
            {'input': 0, 'expect': 2, 'entry': 'another.chaos'}]*4
        seen = []
        original = ProgramBundle.__init__

        def record(bundle, *args, **kwargs):
            original(bundle, *args, **kwargs)
            if bundle.files == definition['files']:
                seen.append(bundle.entry)

        with patch.object(ProgramBundle, '__init__', record):
            result = app.start('demo', 1, payload, mode='source').result()
        self.assertTrue(result['passed'])
        # program_from, then a fresh host check and one alternate source entry.
        self.assertEqual(seen, ['test.chaos', 'test.chaos', 'another.chaos'])

    def test_completion_formatting_and_real_cli_preview(self):
        with patch.object(Evaluator, '_s_invoke', side_effect=AssertionError('unexpected effect')):
            self.assertEqual(analyze(FILES['main.chaos'], files=FILES)['diagnostics'], [])
            labels = {c['label'] for c in analyze(IMPORT + 'F.')['completions']}
            self.assertEqual(labels, {'controller', 'frames', 'run', 'refine'})
            help_ = analyze(IMPORT + 'F.refine(')['signatureHelp']
            self.assertEqual([p['name'] for p in help_['parameters']],
                             ['base', 'module', 'propose', 'cases', 'limit'])
            self.assertEqual(analyze(format_source(FILES['main.chaos']), files=FILES)['diagnostics'], [])
        process = subprocess.run([sys.executable, '-B', '-m', 'chaos', 'run',
                                  str(DEMO / 'main.chaos'), '--config', ':memory:'],
                                 cwd=ROOT, capture_output=True, text=True, timeout=30, check=True)
        self.assertEqual(json.loads(process.stdout)['after']['total'], 42)
