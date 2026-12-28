"""Explicit GitHub updates for portable projects. No background requests or feed changes.

The public release and its asset digest are trusted together over HTTPS. This is
distinct from the managed service's independently signed, locally pinned feed.
"""
import hashlib
from http.client import HTTPException
from io import BytesIO
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, Request, HTTPRedirectHandler

from . import project_environment as env
from .portable import MAX_BYTES, PackageError
from .updater import MAX_MANIFEST_BYTES, _json, compare_versions, validate_url
from .version import __version__


_REPO = 'Cattmonkey/ChaosIntelligence'
_LATEST = f'https://api.github.com/repos/{_REPO}/releases/latest'
_RELEASES = f'https://github.com/{_REPO}/releases'
_ARCHIVE = 'Chaos-Project.zip'


class _GitHubRedirects(HTTPRedirectHandler):
    """Do not follow a repository rename or use an untrusted mirror."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if (req.full_url == _LATEST or
                urlsplit(validate_url(newurl)).netloc not in (
                    'release-assets.githubusercontent.com', 'objects.githubusercontent.com')):
            raise PackageError('Unexpected redirect while fetching the official release')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, limit, *, destination=None, digest=None):
    request = Request(url, headers={'User-Agent': 'Chaos-Project/' + __version__,
                                    'Accept-Encoding': 'identity'})
    try:
        started = time.monotonic()
        with build_opener(_GitHubRedirects()).open(request, timeout=20) as response:
            if response.status != 200:
                raise PackageError('Expected a complete release response')
            size = response.headers.get('Content-Length')
            if size is not None and not 0 <= int(size) <= limit:
                raise PackageError('Unexpected release response size')
            sha = hashlib.sha256()
            count = 0
            with (BytesIO() if destination is None else destination.open('xb')) as stream:
                while True:
                    block = response.read1(min(65536, limit - count + 1))
                    if time.monotonic() - started > (40 if destination is None else 240):
                        raise PackageError('Project download timed out')
                    if not block:
                        break
                    count += len(block)
                    if count > limit:
                        raise PackageError('Release response exceeds its size limit')
                    stream.write(block)
                    sha.update(block)
                if destination is None:
                    return stream.getvalue()
            if count != limit or sha.hexdigest() != digest:
                raise PackageError('Project download differs from the published size or SHA-256')
    except (OSError, HTTPException) as error:
        raise PackageError('Cannot retrieve the GitHub release. Check connectivity or use replace with a local ZIP.') from error


def _latest():
    raw = _fetch(_LATEST, MAX_MANIFEST_BYTES)
    try:
        data = _json(raw)
    except (RecursionError, ValueError) as error:
        raise PackageError('Invalid GitHub release metadata') from error
    if not isinstance(data, dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise PackageError('Expected a published stable release')
    tag = data.get('tag_name')
    if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]{1,10}\.[0-9]{1,10}\.[0-9]{1,10}', tag):
        raise PackageError('Invalid stable release tag')
    url = f'{_RELEASES}/download/{tag}/{_ARCHIVE}'
    assets = data.get('assets')
    if not isinstance(assets, list):
        raise PackageError('Missing release assets')
    matches = [a for a in assets if isinstance(a, dict) and a.get('name') == _ARCHIVE]
    if len(matches) != 1 or matches[0].get('state') != 'uploaded' or matches[0].get('browser_download_url') != url:
        raise PackageError('Missing or ambiguous official project download')
    asset = matches[0]
    digest, size = asset.get('digest'), asset.get('size')
    if not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest):
        raise PackageError('Missing SHA-256 digest for the project ZIP')
    if type(size) is not int or not 0 < size <= MAX_BYTES:
        raise PackageError('Invalid project ZIP size')
    return tag[1:], url, size, digest[7:]


def update(project, *, check=False, locked=False):
    """Never download a package on check, on equality or for a downgrade."""
    try:
        current = env.status(project.root)['version']
    except FileNotFoundError:
        raise PackageError('This project has no bundled runtime. Install the project ZIP first.') from None
    progress = None
    if sys.stderr.isatty() and not check:
        from .project_deployment import Reporter
        progress = Reporter(stream=sys.stderr)
        progress.stage(1, 3, '检查 GitHub 稳定版')
    latest, url, size, digest = _latest()
    order = compare_versions(latest, current)
    report = {'action': 'checked' if check else ('ahead' if order < 0 else 'current'),
              'current': current, 'version': current, 'latest': latest, 'available': order > 0,
              'release': f'{_RELEASES}/tag/v{latest}'}
    if check or order <= 0:
        if progress:
            progress('passed', f'当前版本 {current}，无需更新')
        return report
    if locked and locked != 'exclusive':
        raise PackageError('This older launcher needs the exclusive update command: ./chaos replace --latest')
    if progress:
        progress.stage(2, 3, f'{current} → {latest} · 下载并核对 {_ARCHIVE} ({size / 1048576:.1f} MiB)')
    with tempfile.TemporaryDirectory(prefix='chaos-project-update-') as directory:
        archive = Path(directory) / _ARCHIVE
        _fetch(url, size, destination=archive, digest=digest)
        if progress:
            progress.stage(3, 3, '验证环境并运行语言自检')
        result = env.replace(project, archive, locked=bool(locked), expected_version=latest)
    if progress:
        progress('passed', f'已切换至 {latest}')
    report.update(result, action='updated', previousVersion=current, current=latest, available=False)
    if not result['dependenciesReady']:
        report['next'] = r'.\chaos.cmd setup' if sys.platform == 'win32' else './chaos setup'
    return report
