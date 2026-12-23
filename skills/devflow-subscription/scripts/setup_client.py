"""Set up one personal installation. No credentials or task content on stdout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

from check_client import check


class SetupFailure(Exception):
    pass


def run(args, failure, **kwargs):
    result = subprocess.run(args, capture_output=True, timeout=kwargs.pop('timeout',90), **kwargs)
    if result.returncode:
        raise SetupFailure(failure)
    return result.stdout


WINDOWS_SERVICE = r"""
$ErrorActionPreference='Stop'
$name=$env:DEVFLOW_LABEL
$who=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$action=New-ScheduledTaskAction -Execute $env:DEVFLOW_EXE -Argument $env:DEVFLOW_ARGS -WorkingDirectory $env:DEVFLOW_CWD
$trigger=New-ScheduledTaskTrigger -AtLogOn -User $who
$principal=New-ScheduledTaskPrincipal -UserId $who -LogonType Interactive -RunLevel Limited
$settings=New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$old=Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($old) {
    if (@($old.Actions).Count -ne 1 -or $old.Actions.Execute -notin @($env:DEVFLOW_EXE,$env:DEVFLOW_LEGACY_EXE) -or $old.Actions.Arguments -ne $env:DEVFLOW_ARGS -or $old.Actions.WorkingDirectory -ne $env:DEVFLOW_CWD) {throw 'Unexpected existing task'}
    Stop-ScheduledTask -TaskName $name
}
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name
if ((Get-ScheduledTask -TaskName $name).Actions.Execute -ne $env:DEVFLOW_EXE) {throw 'Registration failed'}
"""


def register(python, supervisor, config):
    service=plistlib.loads(run([str(python),str(supervisor),'--config',str(config),'--print-plist'],'SERVICE_DESCRIPTOR_FAILED'))
    label=service['Label']
    if sys.platform=='win32':
        background=python.with_name('pythonw.exe')
        if not background.is_file():
            raise SetupFailure('PYTHONW_MISSING')
        env=dict(os.environ,DEVFLOW_LABEL=label,DEVFLOW_EXE=str(background),DEVFLOW_LEGACY_EXE=str(python),
                 DEVFLOW_ARGS=subprocess.list2cmdline(['-X','utf8',str(supervisor),'--config',str(config)]),
                 DEVFLOW_CWD=service['WorkingDirectory'])
        shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        run([str(shell),'-NoProfile','-NonInteractive','-Command',WINDOWS_SERVICE],'TASK_SCHEDULER_FAILED',env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    elif sys.platform=='darwin':
        domain=f'gui/{os.getuid()}'
        target=domain+'/'+label
        path=Path.home()/'Library/LaunchAgents'/(label+'.plist')
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.is_symlink() or (path.exists() and plistlib.loads(path.read_bytes())['ProgramArguments']!=service['ProgramArguments']):
            raise SetupFailure('SERVICE_CONFLICT')
        import tempfile
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as out:
            plistlib.dump(service,out)
        os.replace(out.name,path)
        ctl='/bin/launchctl'
        replacing=subprocess.run([ctl,'print',target],capture_output=True).returncode==0
        if replacing:
            run([ctl,'bootout',target],'LAUNCH_AGENT_STOP_FAILED')
        # bootout 返回时 launchd 可能仍在回收旧进程。只重试注册同一服务，不能反复卸载。
        delays=(0.25,0.5,1,2,4) if replacing else ()
        for attempt in range(len(delays)+1):
            try:
                run([ctl,'bootstrap',domain,str(path)],'LAUNCH_AGENT_FAILED')
                break
            except SetupFailure:
                if attempt==len(delays):
                    raise
                time.sleep(delays[attempt])
        run([ctl,'print',target],'LAUNCH_AGENT_NOT_REGISTERED')
    else:
        raise SetupFailure('MANUAL_SERVICE_REQUIRED')


def setup(root,enable=False,reuse=False):
    if sys.version_info<(3,12):
        raise SetupFailure('PYTHON_3_12_REQUIRED')
    if not shutil.which('git'):
        raise SetupFailure('GIT_MISSING')
    record=json.loads((root/'.subscription.json').read_bytes())
    config=Path(record['config'])
    settings=json.loads(config.read_bytes())
    state=Path(settings['state_dir'])
    schedule_path=Path(record['schedule'])
    schedule=json.loads(schedule_path.read_bytes())
    codex=settings.get('client','codex')=='codex'
    runtime=root/'runtime'
    python=runtime/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    requirements=runtime/'requirements.txt'
    stamp=runtime/'.venv/.requirements-sha256'
    digest=hashlib.sha256(requirements.read_bytes()).hexdigest()
    cached=python.is_file() and stamp.is_file() and stamp.read_text().strip()==digest
    if reuse and cached:
        # The installer already checked account, credential and every packaged file.
        current=check(root)
        if current in ('STARTUP_OK','STARTUP_OK_PAUSED'):
            return current
        if codex and current in ('PROJECT_IMPORT_PENDING','SESSION_BINDING_PENDING'):
            return 'CODEX_SCAN_REQUIRED'
        if current in ('RUNNER_BUSY','SCAN_HAS_ISSUES'):
            raise SetupFailure(current)
    if not enable:
        if not python.is_file():
            run([sys.executable,'-m','venv',str(runtime/'.venv')],'VENV_CREATE_FAILED')
        if not cached or subprocess.run([str(python),'-c','import mcp'],capture_output=True,timeout=15).returncode:
            run([str(python),'-m','pip','install','--disable-pip-version-check','-r',str(requirements)],'DEPENDENCY_INSTALL_FAILED',timeout=600)
            stamp.write_text(digest)
        if codex:
            run([str(python),str(root/'scripts/install_worker_skill.py'),'--source',str(root/'worker-skill'),
                 '--skills-home',str(root.parent)],'WORKER_INSTALL_FAILED')
    args=[str(python),'-X','utf8',str(runtime/'scripts/codex_runner.py'),'--config',str(config)]
    code=check(root,preflight=True)
    if code!='PREFLIGHT_OK':
        raise SetupFailure(code)
    run([*args,'probe'],'MCP_INSPECT_FAILED',cwd=config.parent)
    paused=settings.get('paused',True) or (state/'PAUSED').exists()
    if paused and not enable:
        return 'STARTUP_OK_PAUSED'
    sys.path.insert(0,str(runtime/'backend/src'))
    from task_center.agent_runner.runner import atomic_json,state_lock
    started=time.time()
    supervisor=runtime/'scripts/codex_supervisor.py'
    if paused:
        register(python,supervisor,config)
    with state_lock(state):
        if json.loads(config.read_bytes())!=settings:
            raise SetupFailure('CONFIG_CHANGED')
        if paused:
            settings['paused']=False
            atomic_json(config,settings)
            (state/'PAUSED').unlink(missing_ok=True)
        if not codex:
            atomic_json(state/'scan.request',{'client':settings['client']})
        schedule.update(status='ACTIVE',verify_after=started)
        atomic_json(schedule_path,schedule)
    if not paused:
        register(python,supervisor,config)
    if codex and not (schedule.get('automation_id') and schedule.get('targetThreadId')):
        return 'CODEX_HEARTBEAT_REQUIRED'
    return 'CODEX_SCAN_REQUIRED' if codex else 'SCAN_PENDING'


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--reuse',action='store_true')
    parser.add_argument('--enable',action='store_true',help='仅在本人明确要求启用时使用')
    args=parser.parse_args()
    try:
        print(setup(Path(__file__).resolve().parents[1],args.enable,args.reuse))
    except Exception as error:
        print(str(error) if isinstance(error,SetupFailure) else type(error).__name__)
        sys.exit(1)
