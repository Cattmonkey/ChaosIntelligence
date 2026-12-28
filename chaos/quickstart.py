"""Create a first editable, self-contained Chaos experiment without a service."""
import argparse
import json
import os
from pathlib import Path
import sys

from .example_cli import example_path, save_html
from .project import ProjectError, _new_file, select_project
from .project_deployment import Reporter


def _target(name, project):
    if project is not None:
        path = project.path(name)
    else:
        path = Path(name).expanduser().absolute()
    if {part.casefold() for part in path.resolve().parts} & {'.git', '.chaos'}:
        raise ProjectError('Choose a new folder outside .git and .chaos')
    if path.exists() or path.is_symlink():
        raise ProjectError(f'{path} already exists. Open its index.html or run quickstart NEW_FOLDER')
    if not path.parent.is_dir():
        raise ProjectError('The parent directory must exist')
    return path


def create(folder, stage):
    from .cli import start_bundle
    from .framework import Framework
    from .modules import load_file_bundle
    from .settings import Settings

    stage(1, 3, '读取内置的函数演化实验')
    program = load_file_bundle(example_path('evolve'))
    stage(2, 3, '运行本地智能体，拟合观测并验证候选函数')
    # Evaluate only the bundled files, never a previous lab or a user's main.
    with Framework(':memory:', settings=Settings(':memory:')) as app:
        result = start_bundle(app, program, 'report').result()
    stage(3, 3, '保存可编辑源码与离线报告')
    folder.mkdir()
    written = []
    try:
        for name, source in program.files.items():
            path = folder / name
            status = _new_file(path, source.encode('utf-8'))
            written.append((path, status))
        receipt = save_html(result, folder / 'index.html')
    except BaseException:
        for path, status in reversed(written):
            try:
                if os.path.samestat(path.lstat(), status):
                    path.unlink()
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass
        raise
    return dict(receipt, entry=str(folder / program.entry), files=list(program.files))


def main(argv, *, project_mode=False, root=None):
    parser = argparse.ArgumentParser(prog='chaos quickstart', description=__doc__)
    parser.add_argument('folder', nargs='?', default='chaos-lab', help='New folder (default: chaos-lab)')
    parser.add_argument('--open', action='store_true', help='Open the local result in your browser')
    parser.add_argument('--json', action='store_true', help='Print a machine-readable receipt')
    if project_mode:
        parser.add_argument('--directory', help='Project containing the new folder')
    args = parser.parse_args(argv)
    reporter = Reporter(json_mode=args.json)
    from .language import LanguageError
    try:
        project = select_project(args.directory, root) if project_mode else None
        folder = _target(args.folder, project)
        receipt = create(folder, (lambda *_: None) if args.json else reporter.stage)
    except (ValueError, OSError, LanguageError, RuntimeError) as error:
        if args.json:
            print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        else:
            reporter('failed', str(error))
        return 1
    if args.open:
        import webbrowser
        try:
            receipt['opened'] = webbrowser.open(Path(receipt['path']).as_uri())
        except (OSError, webbrowser.Error):
            receipt['opened'] = False
    if args.json:
        print(json.dumps(receipt, ensure_ascii=False))
    else:
        reporter('installed', '打开报告  ' + receipt['path'])
        reporter('编辑', receipt['entry'])
        if args.open and not receipt['opened']:
            reporter('warning', '未能自动启动浏览器，请双击上面的 index.html。')
        reporter('提示', '在报告中比较原函数和候选，再切换到“改写记录”查看每轮失败数。')
    return 0
