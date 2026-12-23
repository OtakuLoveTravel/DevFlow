"""单机源码交付。每个实例使用独立的目录、数据副本和版本指针。"""
import argparse
import fcntl
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess as sp
import sys
import time
from urllib.request import build_opener, ProxyHandler
import uuid

PIN = 'cdde322b93358a9c4a304ba4de414bf20771900f'
REPO = 'https://github.com/OtakuLoveTravel/DevFlow.git'


def require(ok, msg):
    if not ok:
        raise SystemExit(msg)


def write(path, obj):
    tmp = path.with_suffix('.new')
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


def preflight(root, port):
    require(1024 <= port <= 65535, '端口应为 1024 到 65535')
    for cmd in ('git', 'node', 'npm', 'uv'):
        require(shutil.which(cmd), '未安装 ' + cmd)
    version = sp.check_output(['node', '-v'], text=True).strip()
    require(tuple(map(int, version[1:].split('.')[:2])) >= (22, 12), '请使用 Node.js 22.12+')
    require(shutil.disk_usage(root).free > 2 * 1024**3, '可用空间不足 2 GiB')
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', port))
    print('检查通过', version, '端口', port, flush=True)


def build(root, source, ref):
    require(re.fullmatch('[a-f0-9]{40}', ref), '请使用可信的完整 Git 提交号')
    repo = root / 'source.git'
    if not repo.exists():
        sp.run(['git', 'init', '--bare', str(repo)], check=True)
    sp.run(['git', '-C', str(repo), 'fetch', '--depth=1', '--no-tags', source, ref], check=True)
    dest = root / 'releases' / (ref + '-' + uuid.uuid4().hex[:8])
    dest.mkdir(parents=True)
    sp.run(['git', '-C', str(repo), 'read-tree', ref], check=True)
    sp.run(['git', '-C', str(repo), '--work-tree=' + str(dest), 'checkout-index', '--all', '--prefix=' + str(dest) + '/'], check=True)
    env = {**os.environ, 'UV_PROJECT_ENVIRONMENT': str(dest / '.venv')}
    sp.run(['uv', 'sync', '--project', 'backend', '--python', '3.13', '--frozen', '--no-dev', '--no-install-project'],
           cwd=dest, env=env, check=True)
    for cmd in (['ci', '--no-audit', '--no-fund'], ['run', 'build']):
        sp.run(['npm', *cmd], cwd=dest/'frontend', check=True)
    return dest.name


def probe(port):
    base = 'http://127.0.0.1:' + str(port)
    client = build_opener(ProxyHandler({}))
    def read(path):
        with client.open(base + path, timeout=3) as resp:
            return resp.read()
    for name in ('live', 'ready'):
        if json.loads(read('/health/' + name)).get('status') != 'UP':
            raise RuntimeError(name)
    if json.loads(read('/api/v1/demo/availability')).get('enabled') is not False:
        raise RuntimeError('演示未关闭')
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', read('/'))
    if not asset or not read(asset[1].decode()):
        raise RuntimeError('前端资源缺失')
    print('通过：存活、数据库、非演示模式、首页及 JS 资源')


def launch(root, state, lock, admin=None):
    install = root/'releases'/state['release']
    env = {k: os.environ[k] for k in ('HOME','PATH','LANG','TZ') if k in os.environ}
    env.update(PYTHON_DOTENV_DISABLED='1', PYTHONPATH=str(install/'backend/src'),
               TASK_CENTER_DATA_DIR=str(root/'sets'/state['data']),
               TASK_CENTER_PUBLIC_URL=state['url'], TASK_CENTER_SEED_DEMO='0',
               TASK_CENTER_OFFICE_WEATHER='off')
    if admin:
        env.update(TASK_CENTER_ADMIN_EMAIL=admin[0], TASK_CENTER_ADMIN_PASSWORD=admin[1])
    log = root/'server.log'
    with log.open('ab') as out:
        proc = sp.Popen([str(install/'.venv/bin/python'), '-m', 'uvicorn',
                         'task_center.production:app', '--host', '127.0.0.1',
                         '--port', str(state['port']), '--no-access-log'],
                        env=env, cwd=install, stdout=out, stderr=out,
                        pass_fds=(lock.fileno(),))
    try:
        for _ in range(90):
            time.sleep(1)
            if proc.poll() is not None:
                break
            try:
                probe(state['port'])
            except (OSError, ValueError, RuntimeError):
                continue
            if proc.poll() is None:
                return proc
        raise RuntimeError('启动未通过，请查看 ' + str(log))
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=30)
        raise


def inventory(directory):
    result = {}
    for f in sorted(directory.rglob('*')):
        require(not f.is_symlink(), '数据目录含符号链接，停止复制')
        if f.is_file():
            digest = hashlib.sha256()
            with f.open('rb') as src:
                for chunk in iter(lambda: src.read(1024 * 1024), b''):
                    digest.update(chunk)
            result[str(f.relative_to(directory))] = digest.hexdigest()
    return result


def checkdb(folder):
    db = folder/'db/task-center.sqlite3'
    require(db.is_file(), '未找到数据库')
    with sqlite3.connect(db.as_uri()+'?mode=ro', uri=True) as conn:
        require(conn.execute('pragma integrity_check').fetchall() == [('ok',)], '数据库损坏')
        require(conn.execute('select count(*) from users').fetchone()[0], '缺少用户')


def snapshot(root, state):
    src = root/'sets'/state['data']
    checkdb(src)
    hashes = inventory(src)
    key = time.strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8]
    path = root/'copies'/key
    path.mkdir(parents=True)
    shutil.copytree(src, path/'data', symlinks=True)
    require(inventory(path/'data') == hashes, '副本校验失败')
    write(path/'manifest.json', dict(state=state, files=hashes))
    print('备份', key, flush=True)
    return key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices='doctor install start check backup restore upgrade rollback'.split())
    parser.add_argument('--root', type=Path, default=Path.home()/'devflow-instance')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--url')
    parser.add_argument('--email')
    parser.add_argument('--source', default=REPO)
    parser.add_argument('--ref')
    parser.add_argument('--copy')
    parser.add_argument('--confirm', action='store_true')
    a = parser.parse_args()
    os.umask(0o077)
    root = a.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    require(root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o077,
            '请指定专用的私有目录，权限 700')
    action = a.action
    active = root/'current.json'
    state = json.loads(active.read_text()) if active.exists() else None
    if action == 'check':
        require(state, '尚未安装')
        return probe(state['port'])
    lock = (root/'operation.lock').open('a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('实例运行中或已有维护任务，请先停服')
    state = json.loads(active.read_text()) if active.exists() else None
    if action == 'doctor':
        return preflight(root, state['port'] if state else a.port)
    require((action == 'install') == (state is None), '已安装或实例尚未初始化，请检查命令')
    if action == 'backup':
        return snapshot(root, state)
    if action == 'start':
        checkdb(root/'sets'/state['data'])
        preflight(root, state['port'])
        return wait(launch(root, state, lock))
    preflight(root, state['port'] if state else a.port)
    password = None
    target = root/'sets'/uuid.uuid4().hex
    if action == 'install':
        require(a.email and '@' in a.email, '请提供 --email')
        url = a.url or 'http://127.0.0.1:' + str(a.port)
        require(not a.url or re.fullmatch(r'https://[a-zA-Z0-9.-]+(:[0-9]+)?', url), '请填写 HTTPS 地址，不带路径')
        password = getpass.getpass('管理员初始密码（至少 12 位）: ') if sys.stdin.isatty() else sys.stdin.readline().rstrip('\n')
        require(len(password) >= 12, '密码过短')
        candidate = dict(release=build(root, a.source, a.ref or PIN), port=a.port, url=url)
        target.mkdir(parents=True)
    else:
        require(a.confirm, '维护需 --confirm，恢复或回滚将切换到历史数据')
        if action == 'upgrade':
            require(a.ref, '升级请指定 --ref')
            version = build(root, a.source, a.ref)
            key = snapshot(root, state)
        else:
            key = state.get('previous') if action == 'rollback' else a.copy
            require(key and re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{8}', key), '缺少可用备份编号')
        folder = root/'copies'/key
        meta = json.loads((folder/'manifest.json').read_text())
        require(inventory(folder/'data') == meta['files'], '备份校验失败')
        candidate = dict(meta['state'])
        if action == 'upgrade':
            candidate.update(release=version, previous=key)
        else:
            candidate['previous'] = snapshot(root, state)
        shutil.copytree(folder/'data', target, symlinks=True)
        require(inventory(target) == meta['files'], '恢复校验失败')
        checkdb(target)
    candidate['data'] = target.name
    proc = launch(root, candidate, lock, (a.email, password) if password else None)
    try:
        write(active, candidate)
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    print('验收完成，已停止检查实例。使用 start 启动服务。')


def wait(proc):
    try:
        sys.exit(proc.wait())
    except KeyboardInterrupt:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=30)


if __name__ == '__main__':
    main()
