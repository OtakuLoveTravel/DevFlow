"""Offline startup diagnostics. Never scan, claim, or display task or credential data."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def check(root, *, preflight=False):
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
    result = subprocess.run([str(python), '-X', 'utf8', str(runner), '--config', str(config), 'doctor'],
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
    settings = json.loads(config.read_bytes())
    client = settings.get('client','codex')
    worker=root.parent/'devflow-task-worker' if client=='codex' else root/'worker-skill'
    for name in ('SKILL.md','scripts/context.py','scripts/worker.py','references/result.md','references/delivery-review.md'):
        if not (worker/name).is_file() or not (worker/name).stat().st_size:
            return 'WORKER_SKILL_MISSING'
    if not (root/'runtime/scripts/codex_supervisor.py').is_file():
        return 'SUPERVISOR_MISSING'
    schedule_path=Path(record.get('schedule',''))
    if not schedule_path.is_file():
        return 'SCHEDULE_MISSING'
    schedule=json.loads(schedule_path.read_bytes())
    if schedule.get('kind')!=('heartbeat' if client=='codex' else 'local_supervisor'):
        return 'SCHEDULE_MISMATCH'
    if client=='codex':
        if schedule.get('rrule')!='FREQ=MINUTELY;INTERVAL=30':
            return 'SCHEDULE_MISMATCH'
    elif schedule.get('client')!=client or schedule.get('scan_interval_seconds')!=1800:
        return 'SCHEDULE_MISMATCH'
    if preflight:
        return 'PREFLIGHT_OK'
    status=json.loads(result.stdout)
    if status['paused']:
        return 'STARTUP_OK_PAUSED'
    if schedule.get('status')!='ACTIVE':
        return 'SCHEDULE_INACTIVE'
    if client=='codex' and not (schedule.get('automation_id') and schedule.get('targetThreadId')):
        return 'CODEX_HEARTBEAT_REQUIRED'
    health = config.parent/'supervisor-health.json'
    import time
    if not health.is_file():
        return 'SUPERVISOR_NOT_STARTED'
    last = json.loads(health.read_bytes())
    if not last.get('ok') or not 0 <= time.time()-last.get('checked_at',0) <= 120:
        return 'SUPERVISOR_UNHEALTHY'
    since=schedule.get('verify_after',0)
    if last['checked_at']<since:
        return 'SUPERVISOR_NOT_STARTED'
    scanned=status.get('last_scan_at')
    if not scanned or scanned<since:
        return 'SCAN_PENDING'
    if not 0<=time.time()-scanned<=2100:
        return 'SCAN_STALE'
    if (status.get('observed') or {}).get('issues'):
        return 'SCAN_HAS_ISSUES'
    if client=='codex' and (status.get('observed') or {}).get('pending_projects'):
        return 'PROJECT_IMPORT_PENDING'
    if any(j.get('state') in ('claiming','dispatching','dispatch_uncertain') for j in status.get('jobs',[])):
        return 'SESSION_BINDING_PENDING'
    return 'STARTUP_OK'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    try:
        code = check(parser.parse_args().root.resolve())
    except Exception as error:
        code = type(error).__name__
    print(code)
    sys.exit(0 if code in ('STARTUP_OK', 'STARTUP_OK_PAUSED') else 1)
