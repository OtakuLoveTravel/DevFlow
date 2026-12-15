"""Offline startup diagnostics. Never scan, claim, or display task or credential data."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def check(root):
    marker = root/'.subscription.json'
    if not marker.is_file():
        return 'INSTALL_RECORD_MISSING'
    record = json.loads(marker.read_bytes())
    config = Path(record['config'])
    if not config.is_file():
        return 'CONFIG_MISSING'
    python = root/'runtime/.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.is_file():
        return 'VENV_PYTHON_MISSING'
    runner = root/'runtime/scripts/codex_runner.py'
    if not runner.is_file():
        return 'RUNNER_MISSING'
    result = subprocess.run([str(python), '-X', 'utf8', str(runner), '--config', str(config), 'status'],
                            cwd=config.parent, capture_output=True, timeout=40)
    if result.returncode:
        if b"No module named 'fcntl'" in result.stderr:
            return 'WINDOWS_INCOMPATIBLE_RUNNER'
        if b'ModuleNotFoundError' in result.stderr:
            return 'RUNTIME_DEPENDENCY_MISSING'
        try:
            return json.loads(result.stdout)['code']
        except (ValueError, KeyError):
            return 'RUNNER_START_FAILED'
    if not shutil.which('git'):
        return 'GIT_MISSING'
    if not (root.parent/'devflow-task-worker/scripts/context.py').is_file():
        return 'WORKER_SKILL_MISSING'
    settings = json.loads(config.read_bytes())
    if not all(Path(project['directory']).is_dir() for project in settings['projects'].values()):
        return 'PROJECT_DIRECTORY_MISSING'
    if json.loads(result.stdout)['paused']:
        return 'STARTUP_OK_PAUSED'
    health = config.parent/'supervisor-health.json'
    import time
    if not health.is_file():
        return 'SUPERVISOR_NOT_STARTED'
    last = json.loads(health.read_bytes())
    if not last.get('ok') or not 0 <= time.time()-last.get('checked_at',0) <= 120:
        return 'SUPERVISOR_UNHEALTHY'
    return 'STARTUP_OK'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path.home()/'.agents/skills/devflow-subscription')
    try:
        code = check(parser.parse_args().root.resolve())
    except Exception as error:
        code = type(error).__name__
    print(code)
    sys.exit(0 if code in ('STARTUP_OK', 'STARTUP_OK_PAUSED') else 1)
