"""Optional, isolated end-to-end check of the actual web UI and MCP Apps resource."""
import os
from pathlib import Path
import subprocess
import sys
import time

import httpx
import pytest


ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.getenv('DEVFLOW_PLUGIN_BROWSER') != '1',
                                reason='requires a frontend build, Chrome, playwright-core and loopback')


def _serve():
    import socket
    import uvicorn
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        os.environ['TASK_CENTER_PUBLIC_URL'] = url
        from task_center.main import app
        Path('server-url').write_text(url, encoding='ascii')
        server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False))
        server.run(sockets=[sock])


@pytest.mark.parametrize('desktop', [False, True], ids=['touch', 'desktop'])
def test_sandboxed_workbench(tmp_path, desktop):
    _browser_check(tmp_path, 'plugin_browser.cjs', ['--desktop'] if desktop else [])


@pytest.mark.parametrize('script', ['workbench_pagination.cjs', 'workbench_shortcuts.cjs'])
def test_inline_workbench(tmp_path, script):
    subprocess.run(['node', str(Path(__file__).with_name(script).resolve())],
                   cwd=tmp_path, env=_browser_env(tmp_path), check=True, timeout=60)


def test_workspace_layout(tmp_path):
    # Only a private, newly seeded database is exposed. No saved sessions or native profile.
    _browser_check(tmp_path, 'workspace_browser.cjs', [])


def _browser_env(tmp_path):
    env = {k:v for k,v in os.environ.items() if k in {
        'PATH','NODE_PATH','SYSTEMROOT','SystemRoot','TEMP','TMP','TMPDIR','LANG','PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(HOME=str(tmp_path), USERPROFILE=str(tmp_path), DEVFLOW_TEST_PYTHON=sys.executable,
               PYTHONPATH=str(ROOT/'backend/src'), PYTHON_DOTENV_DISABLED='1',
               TASK_CENTER_DISABLE_SCHEDULER='1', TASK_CENTER_SEED_DEMO='1', TASK_CENTER_DEMO_LOCALE='zh-CN',
               TASK_CENTER_DATA_DIR=str(tmp_path/'demo'), DEVFLOW_NO_BROWSER='1')
    return env


def _browser_check(tmp_path, script, flags):
    assert (ROOT/'frontend/dist/index.html').is_file(), '先在 frontend 执行 npm run build'
    env = _browser_env(tmp_path)
    file = Path(__file__).resolve()
    if script == 'workspace_browser.cjs' and os.getenv('DEVFLOW_TEST_WINDOWS_PACKAGES') == '1':
        # Only the local build products. Never inherit the developer's release directory.
        packages = ROOT / 'desktop' / 'windows' / 'dist'
        assert (packages / 'SHA256SUMS.txt').is_file(), '先构建 Windows 客户端'
        env['TASK_CENTER_DESKTOP_RELEASES'] = str(packages)
        env['DEVFLOW_TEST_WINDOWS_PACKAGES'] = '1'
    server = subprocess.Popen([sys.executable, str(file)], cwd=tmp_path, env=env)
    try:
        with httpx.Client(trust_env=False, timeout=2) as probe:
            for _ in range(200):
                assert server.poll() is None, '演示服务提前退出'
                if (tmp_path/'server-url').exists():
                    base = (tmp_path/'server-url').read_text(encoding='ascii')
                    if base:
                        try:
                            if probe.get(base+'/health/ready').is_success:
                                break
                        except httpx.TransportError:
                            pass
                time.sleep(.1)
            else:
                pytest.fail('演示服务未就绪')
        command = ['node', str(file.with_name(script)), base, *flags]
        if script == 'workspace_browser.cjs' and os.getenv('DEVFLOW_UI_EXAMPLES') == '1':
            target = ROOT / '.agent-tmp' / 'devflow-ui' / 'examples'
            target.mkdir(parents=True, exist_ok=True)
            env['DEVFLOW_UI_EXAMPLES'] = str(target)
        subprocess.run(command, cwd=tmp_path, env=env, check=True, timeout=145)
    finally:
        server.terminate()
        try:
            server.wait(timeout=8)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == '__main__':
    _serve()
