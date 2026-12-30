"""Pure actuator arbitration. A decision contains data, never a robot lease."""
from .robot_values import data, fail, finite, validate_actuators


def _channels(values, profile):
    values = data(values)
    if type(values) is not dict or values.keys() != profile.keys():
        fail('Circuit channels must exactly match the actuator profile', 'argument_error')
    return values


def circuit_decide(actuators, proposal, correction, limits):
    """Intersect each local interval with the profile; a single veto blocks all."""
    profile = validate_actuators(actuators)
    proposed, delta, bounds = (_channels(v, profile) for v in (proposal, correction, limits))
    action, limited, blocked = {}, [], []
    for name, spec in profile.items():
        x, d, pair = proposed[name], delta[name], bounds[name]
        if not finite(x) or not finite(d) or not finite(x + d):
            fail('Circuit expected finite proposal, correction and sum', 'argument_error')
        if pair is None:
            blocked.append(name)
            continue
        if (type(pair) is not list or len(pair) != 2 or not all(map(finite, pair))
                or pair[0] > pair[1]):
            fail('Local limit must be [minimum,maximum] or null', 'argument_error')
        lo, hi = max(pair[0], spec['minimum']), min(pair[1], spec['maximum'])
        if lo > hi:
            blocked.append(name)
            continue
        action[name] = min(hi, max(lo, x + d))
        if action[name] != x + d:
            limited.append(name)
    return dict(proposal=proposed, correction=delta, limits=bounds, limited=limited,
                blocked=blocked, action=None if blocked else action)
