"""Shared bounds and by-value snapshots for numerical compute tasks."""
import math
import struct

from .language import LanguageError

MAX_ELEMENTS, MAX_DIMENSION = 10000, 256


def _error(message):
    return LanguageError(message,code='gpu_error')


def _float32(value):
    if type(value) not in (int,float): raise _error('Float32 输入需要有限 Number，不能为 Bool 或对象')
    try:
        result=struct.unpack('!f',struct.pack('!f',value))[0]
    except (OverflowError,struct.error):
        raise _error('数值超出有限 Float32 范围') from None
    if not math.isfinite(result): raise _error('Float32 输入和输出必须有限')
    return result


def _vector(evaluator,values):
    if type(values) is not list or len(values)>MAX_ELEMENTS:raise _error('向量需要至多 10000 项 List')
    result=[]
    for value in values:
        evaluator.tick();result.append(_float32(value))
    return tuple(result)


def _matrix(evaluator,values):
    if type(values) is not list or not values or len(values)>MAX_DIMENSION:
        raise _error('矩阵需要 1–256 行的非空二维 List')
    width=None;result=[];count=0
    for row in values:
        evaluator.tick()
        if type(row) is not list or not row or len(row)>MAX_DIMENSION:
            raise _error('矩阵每行需要 1–256 个数值')
        if width is None:width=len(row)
        if width!=len(row):raise _error('矩阵必须为矩形')
        count+=len(row)
        if count>MAX_ELEMENTS:raise _error('矩阵元素超过 10000')
        copied=[]
        for value in row:evaluator.tick();copied.append(_float32(value))
        result.append(tuple(copied))
    return tuple(result)
