"""Optional, host-bound compute tools. No providers or devices load on import."""
from contextlib import suppress
from math import isfinite
from threading import Lock
from time import sleep

from .extensions import ToolSpec
from .language import ExecutionControl, LanguageError, ResourceLimit


def _positive(value, field):
    if type(value) is not int or value <= 0:
        raise ValueError(f'{field} must be a positive integer')


def _fail(message):
    raise LanguageError(message, code='compute_error')


def _invoke(method, *args, **options):
    # A provider may include private request details in an exception string.
    try:
        return method(*args, **options)
    except (ResourceLimit, ExecutionControl):
        raise
    except Exception:
        raise LanguageError('Compute provider call failed', code='compute_error') from None


def signal_tool(read, *, count, width, name='signal.read'):
    """Expose read(index, context) as a bounded, read-only numeric vector source."""
    _positive(count, 'count')
    _positive(width, 'width')
    if width > 10000 or not callable(read):
        raise ValueError('Expected a reader and at most 10000 coordinates')

    def sample(index, context):
        context.checkpoint()
        if type(index) is not int or not 0 <= index < count:
            _fail('Signal index out of bounds')
        row = _invoke(read, index, context)
        context.checkpoint()
        if type(row) not in (tuple, list) or len(row) != width:
            _fail('Signal vector width mismatch')
        result = list(row)
        try:
            valid = all(type(v) in (int, float) and isfinite(v) for v in result)
        except OverflowError:
            valid = False
        if not valid:
            _fail('Expected finite numeric coordinates within floating-point range')
        return result

    return ToolSpec(name, sample, effect='read', input_type='Int', output_type='List',
                    description=f'Read a {width}-coordinate numeric vector by index in [0, {count}).')


def _compile_qasm(backend, circuits):
    try:
        from qiskit import qasm3, transpile
        from qiskit.providers import BackendV2
        import qiskit_qasm3_import  # noqa: F401 - dependency of qasm3.loads
    except ImportError:
        raise ImportError('qiskit_tool requires qiskit and qiskit-qasm3-import') from None
    if not isinstance(backend, BackendV2):
        raise TypeError('Expected a Qiskit BackendV2')
    compiled = {}
    for key, source in circuits.items():
        circuit = qasm3.loads(source)
        if (len(circuit.cregs) != 1 or circuit.cregs[0].size != circuit.num_clbits
                or not circuit.num_clbits or circuit.num_parameters):
            raise ValueError('Expected a bound circuit with one classical register')
        compiled[key] = transpile(circuit, backend, optimization_level=0)
    return compiled


def _receipt(job, backend_name, circuit, width, shots):
    job_id = _invoke(job.job_id)
    result = _invoke(job.result)
    if (type(job_id) is not str or not job_id.strip()
            or getattr(result, 'job_id', None) != job_id
            or getattr(result, 'backend_name', None) != backend_name
            or getattr(result, 'success', None) is not True):
        _fail('Unsuccessful or mismatched quantum job receipt')
    experiments = getattr(result, 'results', None)
    if type(experiments) is not list or len(experiments) != 1:
        _fail('Expected one quantum experiment')
    reported = getattr(experiments[0], 'shots', None)
    if (type(reported) is not int or reported != shots
            or getattr(experiments[0], 'success', None) is not True):
        _fail('Invalid experiment status or shot count')
    counts = _invoke(result.get_counts)
    if not isinstance(counts, dict) or not 1 <= len(counts) <= min(shots, 10000):
        _fail('Invalid quantum result size')
    histogram = dict(counts)
    for bits, n in histogram.items():
        if (type(bits) is not str or len(bits) != width or not set(bits) <= {'0', '1'}
                or type(n) is not int or n < 0):
            _fail('Invalid measurement outcome or count')
    if sum(histogram.values()) != shots:
        _fail('Measurement counts do not sum to requested shots')
    return {'backend': backend_name, 'jobId': job_id, 'circuit': circuit,
            'shots': shots, 'counts': histogram}


def qiskit_tool(backend, *, circuits, max_shots, name='quantum.sample'):
    """Bind trusted {name: OpenQASM 3} sources and one total shot budget.

    The host supplies an already configured BackendV2 supporting run() and
    JobV1-style results. Compilation happens before any language call. No
    retry or refund on ambiguous submission, cancellation or malformed output.
    """
    _positive(max_shots, 'max_shots')
    if (type(circuits) is not dict or not circuits
            or any(type(k) is not str or not k.strip() or type(v) is not str or not v.strip()
                   for k, v in circuits.items())):
        raise ValueError('Expected a nonempty map of circuit names to OpenQASM 3 sources')
    backend_name = getattr(backend, 'name', None)
    if type(backend_name) is not str or not backend_name.strip():
        raise ValueError('Expected a named quantum backend')
    compiled = _compile_qasm(backend, circuits)
    remaining = max_shots
    lock = Lock()

    def sample(request, context):
        nonlocal remaining
        context.checkpoint()
        if type(request) is not dict or set(request) != {'circuit', 'shots'}:
            _fail('Expected exactly circuit and shots')
        key, shots = request['circuit'], request['shots']
        if type(key) is not str or key not in compiled:
            _fail('Unknown quantum circuit')
        if type(shots) is not int or shots < 1:
            _fail('Expected positive integer shots')
        circuit = compiled[key].copy()
        with lock:
            if shots > remaining:
                _fail('Quantum sampling budget exceeded')
            context.checkpoint()
            remaining -= shots
        job = _invoke(backend.run, circuit, shots=shots)
        try:
            context.checkpoint()
            while not _invoke(job.in_final_state):
                context.checkpoint()
                sleep(0.1)
                context.checkpoint()
        except BaseException:
            # Providers can refuse cancellation. Never mask a hard stop.
            with suppress(Exception):
                job.cancel()
            raise
        context.checkpoint()
        if _invoke(job.done) is not True:
            _fail('Quantum job ended without success')
        receipt = _receipt(job, backend_name, key, circuit.num_clbits, shots)
        context.checkpoint()
        return receipt

    return ToolSpec(name, sample, effect='write', input_type='Record', output_type='Record',
                    description='Sample a host-approved circuit with {circuit, shots}.')
