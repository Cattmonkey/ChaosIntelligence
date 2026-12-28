"""Dense operator pipeline for validated Chaos models, local to one worker call.

The scheduler supplies the optional Torch module and owns device locking. No
model object, tensor or autograd graph crosses the task boundary.
"""


def _softsign(torch):
    # The derivative of x / (1 + abs(x)) by the quotient rule subtracts
    # nearly equal terms. Preserve std/neural's equivalent positive slope
    # even when float32 rounds the output to exactly +1 or -1.
    class Softsign(torch.autograd.Function):
        @staticmethod
        def forward(ctx, x):
            ctx.save_for_backward(x)
            return torch.nn.functional.softsign(x)

        @staticmethod
        def backward(ctx, upstream):
            x, = ctx.saved_tensors
            denominator = 1 + x.abs()
            return upstream / denominator / denominator

    return Softsign.apply


def _readback(torch, outputs, checks, check):
    """Check hidden values and copy the requested tensors in one flat batch."""
    check()
    flat = torch.cat([value.reshape(-1) for value in outputs])
    checks.append(torch.isfinite(flat).all())
    if not torch.stack(checks).all().item():
        raise ValueError('神经网络中间值、梯度和输出必须为有限 Float32')
    check()
    parts = flat.cpu().split([value.numel() for value in outputs])
    check()
    return [part.reshape(value.shape).tolist() for part, value in zip(parts, outputs)]


def execute(torch, payload, target, check):
    """Run a batch of feature extraction, prediction, gradients or one SGD step."""
    check()
    layers, targets, rate = payload['layers'], payload['targets'], payload['rate']
    upstream = payload['upstream']
    differentiate = targets is not None or upstream is not None
    functional = torch.nn.functional
    activations = {'linear': None, 'relu': functional.relu, 'softsign': functional.softsign}
    if differentiate and any(layer[2] == 'softsign' for layer in layers):
        activations['softsign'] = _softsign(torch)

    def tensor(data, track=differentiate):
        return torch.tensor(data, device=target, dtype=torch.float32, requires_grad=track)

    with torch.inference_mode(False), torch.set_grad_enabled(differentiate):
        inputs = values = tensor(payload['inputs'])
        parameters, checks = [], []
        for weights, bias, activation in layers:
            check()
            w, b = tensor(weights), tensor(bias)
            parameters.extend((w, b))
            values = functional.linear(values, w, b)
            # ReLU could otherwise conceal an overflowing negative preactivation.
            checks.append(torch.isfinite(values.detach()).all())
            activate = activations[activation]
            if activate is not None:
                values = activate(values)

        outputs = [values if payload['features'] else values[:, 0]]
        if differentiate:
            check()
            if upstream is not None:
                # VJP of the whole batch. The caller owns any loss reduction.
                objective = values
                seed = tensor(upstream, track=False)
            else:
                errors = outputs[0] - tensor(targets, track=False)
                objective = (0.5 * errors.square()).mean()
                outputs.append(objective)
                seed = None
            dx, *grads = torch.autograd.grad(objective, (inputs, *parameters), grad_outputs=seed)
            check()
            if rate is None:
                outputs.extend((dx, *grads))
            else:
                with torch.no_grad():
                    checks.extend(torch.isfinite(g).all() for g in (dx, *grads))
                    outputs.extend(p - rate * g for p, g in zip(parameters, grads))

        with torch.no_grad():
            data = iter(_readback(torch, outputs, checks, check))

    result = {'device': str(values.device)}
    if payload['features']:
        result['values'] = next(data)
    else:
        predictions = next(data)
        result['prediction'] = predictions if payload['batch'] else predictions[0]
    if targets is not None:
        result['loss'] = next(data)
    if differentiate:
        if rate is None:
            dx = next(data)
            result['input'] = dx if payload['batch'] else dx[0]
            result['layers'] = [{'weights': next(data), 'bias': next(data)} for _ in layers]
        else:
            result['model'] = [{'weights': next(data), 'bias': next(data), 'activation': activation}
                               for _, _, activation in layers]
    return result
