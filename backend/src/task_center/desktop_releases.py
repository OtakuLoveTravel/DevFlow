"""仅从管理员指定的成品目录提供 桌面客户端包，工作目录及用户上传不作为发布源。"""
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from fastapi.responses import FileResponse

from task_center.core.errors import AppError


_PACKAGE = re.compile(r'([0-9a-f]{64})  (DevFlow-(Windows|macOS)-(x64|arm64)-(\d+\.\d+\.\d+)\.zip)', re.ASCII)


@lru_cache(maxsize=8)
def _checksum(path: Path, identity: tuple[int, ...]) -> str:
    """缓存同一个文件的校验值。替换发布文件时重新计算。"""
    with ZipFile(path) as archive:
        binary = 'DevFlow.app/Contents/MacOS/DevFlow' if path.name.startswith('DevFlow-macOS-') else f'{path.stem}/DevFlow.exe'
        if binary not in archive.namelist():
            return ''
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _packages():
    configured = os.getenv('TASK_CENTER_DESKTOP_RELEASES')
    if not configured or not Path(configured).is_absolute():
        return
    root = Path(configured)
    manifest = root / 'SHA256SUMS.txt'
    try:
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 4096:
            return
        entries = manifest.read_text(encoding='ascii').splitlines()
    except (OSError, UnicodeError):
        return
    seen = set()
    for entry in entries:
        match = _PACKAGE.fullmatch(entry)
        if not match:
            continue
        digest, name, system, arch, version = match.groups()
        path = root / name
        try:
            if (system, arch) in seen or path.is_symlink() or not path.is_file():
                continue
            stat = path.stat()
            identity = stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
            if digest != _checksum(path, identity):
                continue
        except (OSError, BadZipFile, UnicodeError):
            continue
        seen.add((system, arch))
        yield path, dict(filename=name, version=version, arch=arch, size=stat.st_size, sha256=digest)


def releases():
    return [item for _,item in _packages()]


def download(filename: str):
    for path,item in _packages():
        if filename == item['filename']:
            return FileResponse(path, media_type='application/zip', filename=filename,
                                headers={'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'})
    raise AppError('NOT_FOUND', '此客户端版本暂未提供，请刷新列表', 404)
