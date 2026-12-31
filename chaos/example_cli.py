"""Discover the same curated entry points from a checkout or installed runtime."""
import argparse
import json
from pathlib import Path
import sys
from typing import NamedTuple

from .resources import resource_directory


class Example(NamedTuple):
    path: str
    title: str
    requires: str = ''


EXAMPLES = {
    'report': Example('showcase/live-report.chaos', '交互报告 · 分组汇总与任务明细'),
    'evolve': Example('learning-core/main.chaos', '函数演化 · 测试候选并选择版本'),
    'quantum': Example('feedback/bell.chaos', '量子模拟 · 两比特测量与反馈'),
    'memory': Example('feedback/reservoir.chaos', '短时记忆 · 观察输入如何随时间衰减'),
    'consolidate': Example('feedback/consolidate.chaos', '策略复核 · 根据新旧任务成绩决定是否采用候选'),
    'retention': Example('feedback/retention.chaos', '持续学习 · 对照旧任务遗忘和新任务表现'),
    'world': Example('feedback/world.chaos', '世界模型 · 推演候选动作并在预测失准时停止采纳'),
    'adapt': Example('feedback/adapt.chaos', '响应变化 · 从回执判断方向与继续行动的收益'),
    'discover': Example('feedback/discover.chaos', '主动观测 · 选择最能区分候选程序的下一次测量'),
    'abstract': Example('feedback/abstract.chaos', '结构发现 · 从多个已验证任务中提取共享函数'),
    'synthesize': Example('feedback/synthesize.chaos', '程序合成 · 从读数生成程序、组合旧函数并独立验收'),
    'strategy': Example('feedback/strategy.chaos', '学习搜索策略 · 按近期验收反馈选择经验和候选预算'),
    'cognition': Example('feedback/cognition.chaos', '元学习 · 让 Bot 学会何时继承、重算、补测或暂缓判断'),
    'plasticity': Example('feedback/plasticity.chaos', '神经可塑性 · 让 Bot 复用、重组或训练新模块，同时保留旧能力'),
    'compact': Example('feedback/consolidate_modules.chaos', '模块重构 · 让 Bot 寻找可替代的连接，复验后腾出容量'),
    'curriculum': Example('feedback/curriculum.chaos', '自主课程 · 从传感器读数选择下一课，记住失败并按需重构'),
    'structure': Example('feedback/structure.chaos', '结构搜索 · 让 Bot 迁移旧函数，学会乘积并复用新网络'),
    'invent': Example('feedback/invent.chaos', '自主探测 · 从空白网络开始，自己选择测量点并验证新结构'),
    'growth': Example('feedback/growth.chaos', '能力进化 · 自选目标，组合已学函数，在后续任务中核算贡献'),
    'architecture': Example('feedback/architecture.chaos', '认知架构 · 创造算子、分化角色并按协作反馈改变执行路径'),
    'library': Example('feedback/library.chaos', '函数归纳 · 并发提出、组合、验证并跨进程复用函数'),
    'transfer': Example('feedback/transfer.chaos', '跨智能体迁移 · 用独立任务复核共享初始权重'),
    'circuit': Example('circuit.chaos', '仿生反馈 · 局部限幅、预测误差和价值学习'),
    'neural': Example('learning-neural.chaos', '神经网络 · 对比一次学习前后的输出'),
    'page': Example('ui-page.chaos', '页面 · 组合标题和正文'),
    'slides': Example('ui-slides.chaos', '演示 · 自动翻页'),
    'torch': Example('torch-controller.chaos', '神经网络 · 复现五轮反馈实验', 'PyTorch'),
}


def example_path(name):
    # Never resolve user-supplied names as paths or search the working directory.
    return resource_directory('examples') / EXAMPLES[name].path


def main(argv, *, launcher='chaos'):
    parser = argparse.ArgumentParser(prog='chaos examples', description=__doc__)
    parser.add_argument('action', nargs='?', choices=('list', 'show'), default='list')
    parser.add_argument('name', nargs='?', choices=EXAMPLES)
    parser.add_argument('--json', action='store_true', help='Machine-readable catalog')
    args = parser.parse_args(argv)
    if args.action == 'show':
        if not args.name or args.json:
            parser.error('usage: chaos examples show NAME')
        try:
            print(example_path(args.name).read_text(encoding='utf-8'), end='')
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    elif args.name:
        parser.error('use chaos examples show NAME to read the entry file')
    elif args.json:
        print(json.dumps({name: item._asdict() for name, item in EXAMPLES.items()}, ensure_ascii=False))
    else:
        for name, item in EXAMPLES.items():
            requires = '  [' + item.requires + ']' if item.requires else ''
            print(f'  {name:9} {item.title}{requires}')
        print(f'\n  {launcher} examples show report\n  {launcher} run --example report --html report.html')
    return 0


def add_run_options(parser):
    parser.add_argument('--example', choices=EXAMPLES, help='Run a bundled example by name')
    parser.add_argument('--html', metavar='NEW.html', help='Export the returned UI to a new offline HTML file')


def validate_options(parser, args):
    if sum(value is not None for value in (args.file, args.source, args.example)) > 1:
        parser.error('choose a file, -c or --example')
    if args.example and getattr(args, 'root', None) is not None:
        parser.error('--example uses its own module root')
    if args.html is not None and (args.stream or args.interactive):
        parser.error('--html cannot be combined with --stream or --interactive')


def html_destination(name):
    """Check before evaluating a potentially effectful program. Recheck on create."""
    path = Path(name).expanduser()
    if path.suffix.lower() != '.html':
        raise ValueError('--html requires a new .html file')
    if {part.casefold() for part in path.resolve().parts} & {'.chaos', '.git'}:
        raise ValueError('--html cannot write to a managed directory')
    if path.exists() or path.is_symlink():
        raise FileExistsError('Refusing to overwrite ' + str(path))
    if not path.parent.is_dir():
        raise FileNotFoundError('Missing output directory: ' + str(path.parent))
    return path


def save_html(result, path):
    from .framework import Framework
    from .project import _new_file

    if not isinstance(result, dict) or set(result) != {'$ui'}:
        raise ValueError('--html requires a program returning a page, report or slides')
    definition = result['$ui']
    export = Framework.ui_export(definition, format='html')
    _new_file(path, export['content'].encode('utf-8'))
    return {'path': str(path), 'kind': definition['kind'], 'hash': export['hash']}
