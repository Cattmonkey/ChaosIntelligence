"""Validate and freeze neural layer trees before a Task can enter the scheduler.

Only the named tuple fields below can enter the worker. The numeric leaves
(weights, scales and biases) are immutable tuples in the user's original shape.
"""
from typing import NamedTuple

from .gpu_data import MAX_DIMENSION, MAX_ELEMENTS, _error, _float32, _matrix, _vector

MAX_LAYERS = 32
MAX_SCORES = 1 << 20
MAX_EXPANSION = 1 << 20
_CONV_ACTIVATIONS = ('linear', 'relu', 'softsign')
_DENSE_ACTIVATIONS = _CONV_ACTIVATIONS + ('square',)


class Dense(NamedTuple):
    weights: tuple
    bias: tuple
    activation: str


class Conv1d(NamedTuple):
    kind: str
    channels: int
    kernel: int
    weights: tuple
    bias: tuple
    activation: str
    stride: int
    padding: int


class Conv2d(NamedTuple):
    kind: str
    channels: int
    height: int
    width: int
    kernel: int
    weights: tuple
    bias: tuple
    activation: str
    stride: int
    padding: int


class Transpose(NamedTuple):
    kind: str
    rows: int
    columns: int


class Norm(NamedTuple):
    kind: str
    width: int
    scale: tuple
    bias: tuple
    epsilon: float


class Attention(NamedTuple):
    kind: str
    width: int
    heads: int
    causal: bool


class Transformer(NamedTuple):
    kind: str
    width: int
    heads: int
    causal: bool
    qkv: Dense
    project: Dense
    expand: Dense
    reduce: Dense
    norm1: Norm
    norm2: Norm


def _dimension(n):
    if type(n) is not int or not 1 <= n <= MAX_DIMENSION:
        raise _error(f'神经网络维度和步长需要 1–{MAX_DIMENSION} 的 Int')
    return n


def _schema(row, spec):
    if (type(row) is not dict or len(row) != len(spec._fields)
            or row.keys() != set(spec._fields)):
        raise _error(f'{spec.__name__} 层需要且仅包含 ' + '、'.join(spec._fields))


class _Plan:
    def __init__(self, evaluator, batch, width, supervised):
        self.evaluator = evaluator
        self.batch = batch
        self.count = batch * (width + int(supervised))
        self.scores = self.expansion = 0

    def _charge(self, count):
        self.count += count
        if self.count > MAX_ELEMENTS:
            raise _error(f'神经网络参数、输入和目标总数超过 {MAX_ELEMENTS}')

    def _affine(self, row, inputs, outputs=None, *, linear=False, activations=_DENSE_ACTIVATIONS):
        activation = row['activation']
        if type(activation) is not str or activation not in activations:
            raise _error('未知神经网络激活函数，支持 ' + '、'.join(activations))
        if linear and activation != 'linear':
            raise _error('Transformer 投影需要 linear 激活')
        weights, bias = row['weights'], row['bias']
        if (type(weights) is not list or type(bias) is not list or len(weights) != len(bias)
                or outputs is not None and len(weights) != outputs):
            raise _error('神经网络权重与偏置维度不匹配')
        self._charge(len(weights) * (inputs + 1))
        weights = _matrix(self.evaluator, weights)
        if len(weights[0]) != inputs:
            raise _error('神经网络输入与权重维度不匹配')
        return Dense(weights, _vector(self.evaluator, bias), activation)

    def _norm(self, row, width):
        _schema(row, Norm)
        if (type(row['kind']) is not str or row['kind'] != 'norm' or _dimension(row['width']) != width
                or any(type(row[k]) is not list or len(row[k]) != width for k in ('scale','bias'))):
            raise _error('层归一化参数宽度不匹配')
        if _float32(row['epsilon']) <= 0:
            raise _error('层归一化 epsilon 需要正数')
        self._charge(2 * width)
        return Norm('norm', width, _vector(self.evaluator, row['scale']),
                    _vector(self.evaluator, row['bias']), row['epsilon'])

    def _conv(self, row, size, spec):
        _schema(row, spec)
        channels, kernel, stride = (_dimension(row[k]) for k in ('channels','kernel','stride'))
        padding = row['padding']
        if type(padding) is not int or not 0 <= padding < kernel:
            raise _error('卷积 padding 需要小于 kernel 的非负 Int')
        if spec is Conv1d:
            axes = (size // channels,)
        else:
            axes = (_dimension(row['height']), _dimension(row['width']))
        volume = channels
        area = 1
        for axis in axes:
            volume *= axis
            area *= _dimension((axis + 2 * padding - kernel) // stride + 1)
        if volume != size:
            raise _error('卷积输入形状与展平长度不匹配')
        params = self._affine(row, channels * kernel ** len(axes), activations=_CONV_ACTIVATIONS)
        shape = {} if spec is Conv1d else {'height': axes[0], 'width': axes[1]}
        layer = spec(kind=row['kind'], channels=channels, kernel=kernel,
                     stride=stride, padding=padding, **shape, **params._asdict())
        return layer, _dimension(len(params.bias) * area)

    def _attention(self, row, tokens, width, spec):
        _schema(row, spec)
        heads, causal = _dimension(row['heads']), row['causal']
        if width % heads or type(causal) is not bool:
            raise _error('注意力 width 必须能被 heads 整除，causal 必须为 Bool')
        self.scores += self.batch * heads * tokens ** 2
        if self.scores > MAX_SCORES:
            raise _error(f'注意力矩阵总规模超过 {MAX_SCORES}')
        if spec is Attention:
            return Attention('attention', width, heads, causal)

        def projection(name, inputs, outputs=None):
            _schema(row[name], Dense)
            return self._affine(row[name], inputs, outputs, linear=True)

        qkv = projection('qkv', width, 3 * width)
        project = projection('project', width, width)
        expand = projection('expand', width)
        hidden = len(expand.bias)
        self.expansion += self.batch * tokens * hidden
        if self.expansion > MAX_EXPANSION:
            raise _error(f'Transformer 前馈中间值总数超过 {MAX_EXPANSION}')
        reduce = projection('reduce', hidden, width)
        return Transformer('transformer', width, heads, causal, qkv, project, expand, reduce,
                           self._norm(row['norm1'], width), self._norm(row['norm2'], width))

    def layer(self, row, size):
        if type(row) is not dict:
            raise _error('神经网络层需要 Record')
        if 'kind' not in row:
            _schema(row, Dense)
            layer = self._affine(row, size)
            return layer, len(layer.bias)
        kind = row['kind']
        if type(kind) is not str or kind not in ('conv1d','conv2d','transpose','norm','attention','transformer'):
            raise _error('未知神经网络层类型')
        if kind in ('conv1d', 'conv2d'):
            return self._conv(row, size, Conv1d if kind == 'conv1d' else Conv2d)
        if kind == 'transpose':
            _schema(row, Transpose)
            rows, columns = _dimension(row['rows']), _dimension(row['columns'])
            if rows * columns != size:
                raise _error('转置维度与展平长度不匹配')
            return Transpose(kind, rows, columns), size
        width = _dimension(row.get('width'))
        if size % width:
            raise _error('展平长度必须为每个位置特征宽度的整数倍')
        if kind == 'norm':
            return self._norm(row, width), size
        return self._attention(row, size // width, width,
                               Attention if kind == 'attention' else Transformer), size


def compile_layers(evaluator, model, batch, width, supervised):
    if type(model) is not list or not 1 <= len(model) <= MAX_LAYERS:
        raise _error(f'神经网络需要 1–{MAX_LAYERS} 层')
    plan = _Plan(evaluator, batch, width, supervised)
    layers = []
    for row in model:
        evaluator.tick()
        layer, width = plan.layer(row, width)
        layers.append(layer)
    return tuple(layers), width, plan.count
