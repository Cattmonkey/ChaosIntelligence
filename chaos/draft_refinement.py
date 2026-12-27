"""The editor drives std/feedback with proposed source as data, never as host code."""
from .evaluation import EvaluationBudget, probe_cases
from .extensions import json_copy
from .ide_context import module_path, source_limits
from .language import Evaluator, LanguageError, Native
from .program_values import builtins as program_builtins, compile_definition


_DRIVER = '''
import "std/feedback" as F;
fn choose(signal) { proposal(signal.turn) }
let result = await F.refine(base, path, choose, cases, count);
let changed = result.passed && length(result.history) > 0;
let source = if changed { program_info(result.candidate).files[path] } else { null };
{source: source, report: {passed: result.passed, changed: changed, history: result.history,
 definitionHash: result.report.definitionHash, casesHash: result.report.casesHash}}
'''


def refine_draft(files, entry, versions, request, *, check, clean, capabilities, tool_descriptors):
    """Return a compact report and an optional replacement for the private draft."""
    path = module_path(request['path'])
    proposals = request['proposals']
    if path == entry or path not in files:
        raise ValueError('Choose an existing module other than the entry')
    if type(proposals) is not list or not 1 <= len(proposals) <= 4:
        raise ValueError('Provide 1–4 complete candidate sources')
    if clean(request) != request:
        raise ValueError('Refinement inputs contain configured credentials')
    for source in proposals:
        source_limits({**files, path: source})

    # Give the fixed language driver one bounded, probe-only host. The worker
    # never receives an Engine, a Store, a model client or a project origin.
    budget = EvaluationBudget(100000, 5, None, check)

    def probe(operation, payload):
        if operation != 'probe':
            raise LanguageError('Drafts can only probe programs', code='capability_error')
        compiled = compile_definition(payload['definition'], checkpoint=budget.tick)
        return probe_cases(compiled, payload['cases'], budget=budget, capabilities=capabilities,
                           tool_descriptors=tool_descriptors, cancelled=None,
                           describe_error=lambda error: error.code if isinstance(error, LanguageError) else 'invalid_result')

    definition = {'kind': 'program', 'files': files, 'entry': entry, 'languageVersions': versions}
    runner = Evaluator(program_handler=probe, cancelled=lambda: budget.tick() or False, timeout=5)
    # Each source is bounded individually. Large bundles travel as a validated
    # Program, never through the smaller general-purpose JSON binding limit.
    base = program_builtins(runner)['program_from'](definition)
    proposal = Native('proposal', lambda turn: proposals[turn - 1], runner)
    result = runner.run(_DRIVER, {'base': base, 'path': path, 'proposal': proposal,
                                  'count': len(proposals), 'cases': request['cases']})
    check()
    # The language selects the source. Only the compact report reaches the model.
    return json_copy(result['report']), result['source']
