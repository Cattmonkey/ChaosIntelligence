"""Neural operator pipeline for validated Chaos models, local to one worker call.

The scheduler supplies the optional Torch module and owns device locking. No
model object, tensor or autograd graph crosses the task boundary.
"""


from .neural_plan import Attention, Conv1d, Conv2d, Dense, Norm, Transformer, Transpose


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


def _parameters(layer, convert, *, restore=False, gradient=False):
    """Use one traversal in both directions so gradients cannot shift slots.

    Named records nest sublayers, plain tuples are parameter arrays. Everything
    else is static metadata, kept on model updates and omitted from gradients.
    """
    result = {}
    for name, field in layer._asdict().items():
        if type(field) is tuple:
            result[name] = convert(field)
        elif isinstance(field, tuple):
            result[name] = _parameters(field, convert, restore=restore, gradient=gradient)
        elif not gradient:
            result[name] = field
    return result if restore else type(layer)(**result)


class _Forward:
    """One graph per task. Tensors keep batch as their leading dimension."""

    def __init__(self, torch, check, differentiate):
        self.torch = torch
        self.fn = torch.nn.functional
        self.check = check
        self.checks = []
        self.differentiate = differentiate
        self.softsign = None

    def finite(self, x):
        # Check before masking, normalizing or applying an activation. The
        # device reductions are read together at the single result boundary.
        self.checks.append(self.torch.isfinite(x.detach()).all())
        return x

    def activate(self, x, kind):
        self.finite(x)
        if kind == 'relu':
            return self.fn.relu(x)
        if kind == 'square':
            return self.finite(x.square())
        if kind == 'softsign':
            if self.softsign is None:
                self.softsign = _softsign(self.torch) if self.differentiate else self.fn.softsign
            return self.softsign(x)
        return x

    def linear(self, layer, x):
        return self.activate(self.fn.linear(x, layer.weights, layer.bias), layer.activation)

    def norm(self, layer, x):
        # With a finite input but overflowing variance LayerNorm can produce
        # an apparently valid vector of zeros. Reject that hidden failure.
        values = x.detach()
        centered = values - values.mean(dim=-1, keepdim=True)
        self.finite(centered.square().mean(dim=-1) + layer.epsilon)
        return self.finite(self.fn.layer_norm(x, (layer.width,), layer.scale, layer.bias, layer.epsilon))

    def attention(self, layer, q, k, v):
        self.check()
        batch, tokens, width = q.shape
        def split(x):
            return x.reshape(batch, tokens, layer.heads, width // layer.heads).transpose(1, 2)

        y = self.fn.scaled_dot_product_attention(split(q), split(k), split(v),
                                                 dropout_p=0.0, is_causal=layer.causal)
        return self.finite(y.transpose(1, 2).reshape(batch, tokens, width))

    def encoder(self, layer, x):
        qkv = self.linear(layer.qkv, self.norm(layer.norm1, x))
        attended = self.attention(layer, *qkv.chunk(3, dim=-1))
        residual = self.finite(x + self.linear(layer.project, attended))
        self.check()
        hidden = self.linear(layer.expand, self.norm(layer.norm2, residual))
        return self.finite(residual + self.linear(layer.reduce, self.fn.gelu(hidden)))

    def apply(self, layer, x):
        self.check()
        batch = x.shape[0]
        if isinstance(layer, Dense):
            return self.linear(layer, x)
        if isinstance(layer, Transpose):
            return x.reshape(batch, layer.rows, layer.columns).transpose(1, 2).reshape(batch, -1)
        if isinstance(layer, (Conv1d, Conv2d)):
            if isinstance(layer, Conv1d):
                conv, axes = self.fn.conv1d, (-1,)
            else:
                conv, axes = self.fn.conv2d, (layer.height, layer.width)
            kernel = (layer.kernel,) * len(axes)
            weights = layer.weights.reshape(-1, layer.channels, *kernel)
            y = conv(x.reshape(batch, layer.channels, *axes), weights, layer.bias,
                     stride=layer.stride, padding=layer.padding)
            return self.activate(y, layer.activation).flatten(1)
        x = x.reshape(batch, -1, layer.width)
        if isinstance(layer, Norm):
            y = self.norm(layer, x)
        elif isinstance(layer, Attention):
            y = self.attention(layer, x, x, x)
        elif isinstance(layer, Transformer):
            y = self.encoder(layer, x)
        else:
            raise ValueError('未知神经网络执行计划')
        return y.flatten(1)


def execute(torch, payload, target, check):
    """Execute an immutable layer plan and return only ordinary Chaos data."""
    check()
    layers, targets, rate = payload['layers'], payload['targets'], payload['rate']
    upstream = payload['upstream']
    differentiate = targets is not None or upstream is not None
    graph = _Forward(torch, check, differentiate)
    parameters = []

    def tensor(data, track=differentiate):
        return torch.tensor(data, device=target, dtype=torch.float32, requires_grad=track)

    def parameter(data):
        value = tensor(data)
        parameters.append(value)
        return value

    with torch.inference_mode(False), torch.set_grad_enabled(differentiate):
        inputs = values = tensor(payload['inputs'])
        for layer in layers:
            check()
            values = graph.apply(_parameters(layer, parameter), values)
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
                    graph.finite(dx)
                    for param, grad in zip(parameters, grads):
                        check()
                        outputs.append(param - rate * graph.finite(grad))

        with torch.no_grad():
            data = iter(_readback(torch, outputs, graph.checks, check))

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
        key = 'layers' if rate is None else 'model'
        result[key] = [_parameters(layer, lambda _: next(data), restore=True, gradient=rate is None)
                       for layer in layers]
    return result
