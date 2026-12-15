#!/usr/bin/env python3
"""Lightweight one-minute lease supervision, without a model invocation."""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'src'))
from task_center.agent_runner.runner import atomic_json


def service_plist(python, script, config_path, config):
    root = Path(config_path).resolve().parent
    identity = config.get('credential_id')
    label = 'com.devflow.codex-supervisor'
    if identity:
        label += '-' + hashlib.sha256(identity.encode()).hexdigest()[:16]
    paths = [p for p in os.get_exec_path() if Path(p).is_absolute()]
    extra = {'EnvironmentVariables':{'PATH':os.pathsep.join(paths)}}
    if config.get('client','codex')!='codex':
        label += '-'+config['client']
    return {**extra,'Label':label,
            'ProgramArguments':[str(python),str(script),'--config',str(Path(config_path).resolve())],
            'WorkingDirectory':config['controller_directory'], 'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':30,
            'StandardOutPath':str(root/'supervisor.stdout.log'),'StandardErrorPath':str(root/'supervisor.stderr.log')}


def main():
    if sys.platform == 'win32' and sys.stdout is not None:
        sys.stdout.reconfigure(encoding='utf-8')
    p=argparse.ArgumentParser(description='个人订阅监督及 CLI 客户端定时调度')
    p.add_argument('--config',required=True)
    p.add_argument('--print-plist',action='store_true')
    args=p.parse_args(); path=Path(args.config).resolve();config=json.loads(path.read_text(encoding='utf-8-sig'))
    if args.print_plist:
        import plistlib
        sys.stdout.buffer.write(plistlib.dumps(service_plist(sys.executable,Path(__file__).resolve(),path,config)))
        return
    stop=threading.Event()
    for signum in (signal.SIGTERM,signal.SIGINT):signal.signal(signum,lambda *_:stop.set())
    if config.get('client','codex')!='codex':
        from task_center.agent_runner.cli_dispatch import serve
        return serve(path,config,stop)
    runner=Path(__file__).with_name('codex_runner.py')
    # pythonw has no console. The runner needs regular redirected stdout for JSON.
    interpreter=Path(sys.executable).with_name('python.exe') if sys.platform=='win32' else sys.executable
    while not stop.is_set():
        health={'pid':__import__('os').getpid(),'checked_at':time.time()}
        try:
            result=subprocess.run([str(interpreter),str(runner),'--config',str(path),'supervise'],
                cwd=config['controller_directory'],creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),capture_output=True,text=True,encoding='utf-8',timeout=55)
            payload=json.loads(result.stdout) if result.stdout else {}
            health.update(ok=result.returncode==0 and not payload.get('issues'),code=payload.get('code'),issue_count=len(payload.get('issues',[])))
        except Exception as error:
            health.update(ok=False,code=type(error).__name__)
        atomic_json(path.parent/'supervisor-health.json',health)
        stop.wait(60)


if __name__=='__main__':main()
