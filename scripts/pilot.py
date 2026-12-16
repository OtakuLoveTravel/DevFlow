"""Launch a fresh loopback-only trial or print a local, non-identifying checklist."""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def diagnostics(root=ROOT):
    packages = {}
    for package in ('fastapi', 'uvicorn', 'sqlalchemy', 'alembic', 'mcp', 'python-dotenv'):
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    return dict(system=platform.system(), python=platform.python_version(), packages=packages,
                web_build=(root/'frontend/dist/index.html').is_file(),
                docker_cli=bool(shutil.which('docker')), compose_manifest=(root/'deploy/compose.image.yaml').is_file())


def environment(folder):
    allowed = ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL')
    return {**{name: os.environ[name] for name in allowed if name in os.environ},
            'PYTHONPATH': str(ROOT/'backend/src'), 'PYTHON_DOTENV_DISABLED': '1',
            'TASK_CENTER_DATA_DIR': str(folder), 'TASK_CENTER_SEED_DEMO': '1',
            'TASK_CENTER_DISABLE_SCHEDULER': '1'}


def main():
    parser = argparse.ArgumentParser(description='每次启动使用新的合成试用库，仅监听本机。')
    parser.add_argument('--diagnose', action='store_true', help='仅显示本机环境摘要')
    args = parser.parse_args()
    report = diagnostics()
    if args.diagnose:
        print(json.dumps(report, indent=2))
        return 0
    if not report['web_build'] or not all(report['packages'].values()):
        parser.error('请先安装开发依赖并执行 npm --prefix frontend run build')
    parts = report['packages']['python-dotenv'].split('.')[:2]
    if not all(x.isdigit() for x in parts) or tuple(map(int, parts)) < (1, 2):
        parser.error('试用环境需 python-dotenv >= 1.2 以关闭 .env 加载')
    root = ROOT/'.agent-tmp/pilot'
    root.mkdir(parents=True, exist_ok=True)
    print('本机演示 · 以 Uvicorn 启动成功后显示的地址为准，打开 /office · Ctrl+C 停止并清理本次数据', flush=True)
    command = [sys.executable, '-m', 'uvicorn', 'task_center.main:app', '--host',
               '127.0.0.1', '--port', '0', '--no-access-log']
    with tempfile.TemporaryDirectory(dir=root, prefix='trial-') as folder:
        try:
            return subprocess.call(command, cwd=ROOT, env=environment(folder))
        except KeyboardInterrupt:
            return 130


if __name__ == '__main__':
    raise SystemExit(main())
