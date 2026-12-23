"""Use a real packaged runner and a temporary Git repository, never register a real OS service."""
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import site
import subprocess
import sys
import time
import zipfile

import pytest

from task_center.agent_subscription import bundle_bytes
from test_subscription_setup import module,resources


@pytest.fixture
def installed(tmp_path,monkeypatch):
    with zipfile.ZipFile(io.BytesIO(bundle_bytes())) as z:
        z.extractall(tmp_path)
    root=tmp_path/'devflow-subscription'
    monkeypatch.syspath_prepend(str(root/'scripts'))
    spec=importlib.util.spec_from_file_location('setup_client',root/'scripts/setup_client.py')
    setup=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    return root,setup


@pytest.mark.skipif(os.name=='nt',reason='POSIX test venv symlink')
def test_offline_check_defers_git_to_claim_but_requires_schedule_and_fresh_scan(installed,tmp_path,monkeypatch):
    root,setup=installed
    m=module()
    key,manifest,profile=resources(tmp_path)
    repo=tmp_path/'研发 空格'
    repo.mkdir()
    profile['projects']=[{'id':'p1','git_url':'https://git.example/project.git'}]
    config=m.personal_config(manifest,profile,'成员甲',key,root,{'p1':{'directory':str(repo),'codex_project_id':'desktop'}})
    personal=Path(config['controller_directory'])
    path=personal/'config.json'
    schedule=personal/'schedule.json'
    m.private_json(path,config)
    m.private_json(root/'.subscription.json',{'config':str(path),'schedule':str(schedule)})
    python=root/'runtime/.venv/bin/python'
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    monkeypatch.setenv('PYTHONPATH',os.pathsep.join(site.getsitepackages()))
    (tmp_path/'devflow-task-worker').symlink_to(root/'worker-skill',target_is_directory=True)
    assert setup.check(root)=='SCHEDULE_MISSING'
    subprocess.run(['git','init','-b','master',str(repo)],check=True)
    assert setup.check(root)=='SCHEDULE_MISSING'
    subprocess.run(['git','-C',str(repo),'remote','add','origin','git@git.example:project.git'],check=True)
    assert setup.check(root)=='SCHEDULE_MISSING'
    descriptor=m.schedule_descriptor(config,path,root)
    m.private_json(schedule,descriptor)
    registered=[]
    monkeypatch.setattr(setup,'run',lambda *a,**kw:b'')
    monkeypatch.setattr(setup,'register',lambda *args:registered.append(args))
    assert setup.setup(root)=='CODEX_HEARTBEAT_REQUIRED'
    assert len(registered)==1
    assert setup.check(root)=='CODEX_HEARTBEAT_REQUIRED'
    descriptor.update(automation_id='auto',targetThreadId='fixed')
    schedule.write_text(json.dumps(descriptor))
    m.private_json(personal/'supervisor-health.json',dict(ok=True,checked_at=time.time()))
    assert setup.check(root)=='SCAN_PENDING'
    state=Path(config['state_dir'])/'state.json'
    state.write_text(json.dumps(dict(schema=1,jobs={},last_scan_at=time.time(),observed={'pending_projects':1})))
    assert setup.check(root)=='PROJECT_IMPORT_PENDING'
    state.write_text(json.dumps(dict(schema=1,jobs={'task':{'state':'dispatching'}},last_scan_at=time.time(),observed={})))
    assert setup.check(root)=='SESSION_BINDING_PENDING'
    for age,code in [(2200,'SCAN_STALE'),(2,'STARTUP_OK')]:
        state.write_text(json.dumps(dict(schema=1,jobs={},last_scan_at=time.time()-age,observed={'issues':[]})))
        assert setup.check(root)==code
    with monkeypatch.context() as mp:
        mp.setattr(setup,'run',lambda *a,**kw:pytest.fail('unnecessary reinstall or inspect'))
        assert setup.setup(root,reuse=True)=='STARTUP_OK'
        assert len(registered)==1
    config['paused']=True
    path.write_text(json.dumps(config))
    assert setup.setup(root)=='STARTUP_OK_PAUSED' and len(registered)==1


def test_windows_registration_uses_user_logon_and_literal_paths(installed,monkeypatch):
    root,setup=installed
    calls=[]
    def capture(args,code,**kwargs):
        calls.append((args,kwargs))
        return plistlib.dumps(dict(Label='devflow-example',WorkingDirectory=str(root)))
    monkeypatch.setattr(setup,'run',capture)
    monkeypatch.setattr(sys,'platform','win32')
    monkeypatch.setenv('SystemRoot',str(root))
    script=root/"研发 O'Brien"/'supervisor.py'
    (root/'pythonw.exe').touch()
    setup.register(root/'python.exe',script,root/'config.json')
    args,kwargs=calls[-1]
    assert kwargs['env']['DEVFLOW_EXE']==str(root/'pythonw.exe')
    assert kwargs['env']['DEVFLOW_LEGACY_EXE']==str(root/'python.exe')
    assert 'DEVFLOW_LEGACY_EXE' in args[-1] and 'Actions.Arguments' in args[-1]
    assert 'Register-ScheduledTask' in args[-1] and '-AtLogOn' in args[-1] and '-RunLevel Limited' in args[-1]
    assert str(script) not in args[-1] and str(script) in kwargs['env']['DEVFLOW_ARGS']


@pytest.mark.skipif(os.name=='nt',reason='LaunchAgents are macOS only')
def test_mac_register_updates_one_launch_agent(installed,monkeypatch,tmp_path):
    root,setup=installed
    monkeypatch.setattr(sys,'platform','darwin')
    monkeypatch.setenv('HOME',str(tmp_path))
    script=root/'runtime/scripts/codex_supervisor.py'
    config=root/'config.json'
    config.write_text(json.dumps(dict(controller_directory=str(root),credential_id='test')))
    calls=[]
    real_run=setup.run
    def invoke(args,code,**kwargs):
        if args[0]=='/bin/launchctl':
            calls.append(args)
            return b''
        return real_run(args,code,**kwargs)
    # Build the real descriptor with the test interpreter, simulate only launchctl.
    monkeypatch.setattr(setup,'run',invoke)
    original=subprocess.run
    def fake_ctl(args,**kwargs):
        if args[0]=='/bin/launchctl':
            return subprocess.CompletedProcess(args,0 if calls else 1)
        return original(args,**kwargs)
    monkeypatch.setattr(subprocess,'run',fake_ctl)
    for _ in range(2):
        setup.register(Path(sys.executable),script,config)
    plist,=(tmp_path/'Library/LaunchAgents').glob('*.plist')
    service=plistlib.loads(plist.read_bytes())
    assert service['WorkingDirectory']==str(root)
    assert service['ProgramArguments'][-1]==str(config)
    assert [call[1] for call in calls]==['bootstrap','print','bootout','bootstrap','print']
    assert calls[0]==calls[3]


@pytest.mark.skipif(os.name=='nt',reason='LaunchAgents are macOS only')
@pytest.mark.parametrize('failures',[1,3,99])
def test_mac_update_retries_bootstrap_after_async_bootout(installed,monkeypatch,tmp_path,failures):
    root,setup=installed
    monkeypatch.setattr(sys,'platform','darwin')
    monkeypatch.setenv('HOME',str(tmp_path))
    config=root/'config.json'
    service=dict(Label='com.devflow.test',ProgramArguments=['python','supervisor','--config',str(config)])
    calls=[]
    delays=[]
    def invoke(args,code,**kwargs):
        if args[0]!='/bin/launchctl':
            return plistlib.dumps(service)
        calls.append(args[1])
        if args[1]=='bootstrap' and calls.count('bootstrap')<=failures:
            raise setup.SetupFailure(code)
        return b''
    monkeypatch.setattr(setup,'run',invoke)
    monkeypatch.setattr(subprocess,'run',lambda args,**kwargs:subprocess.CompletedProcess(args,0))
    monkeypatch.setattr(setup.time,'sleep',delays.append)
    if failures==99:
        with pytest.raises(setup.SetupFailure,match='LAUNCH_AGENT_FAILED'):
            setup.register(Path(sys.executable),root/'supervisor.py',config)
        assert calls==['bootout']+['bootstrap']*6
    else:
        setup.register(Path(sys.executable),root/'supervisor.py',config)
        assert calls==['bootout']+['bootstrap']*(failures+1)+['print']
    assert len(delays)==min(failures,5) and 0<sum(delays)<=10
    assert len(list((tmp_path/'Library/LaunchAgents').glob('*.plist')))==1


def test_windows_background_supervisor_captures_runner_without_console(installed,monkeypatch):
    root,_=installed
    script=root/'runtime/scripts/codex_supervisor.py'
    spec=importlib.util.spec_from_file_location('supervisor',script)
    supervisor=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(supervisor)
    config=root/'config.json'
    config.write_text(json.dumps(dict(controller_directory=str(root))))
    calls=[]
    def simulate(args,**kwargs):
        calls.append((args,kwargs))
        return subprocess.CompletedProcess(args,0,'{"issues":[]}')
    with monkeypatch.context() as mp:
        mp.setattr(sys,'argv',[str(script),'--config',str(config)])
        mp.setattr(sys,'platform','win32')
        mp.setattr(sys,'executable',str(root/'pythonw.exe'))
        mp.setattr(sys,'stdout',None)
        mp.setattr(subprocess,'CREATE_NO_WINDOW',0x08000000,raising=False)
        mp.setattr(subprocess,'run',simulate)
        mp.setattr(supervisor.signal,'signal',lambda *args:None)
        mp.setattr(supervisor.threading.Event,'wait',lambda self,seconds:self.set())
        supervisor.main()
    (args,kwargs),=calls
    assert args[0]==str(root/'python.exe') and args[-1]=='supervise'
    assert kwargs['creationflags']==0x08000000 and kwargs['capture_output']
    assert json.loads((root/'supervisor-health.json').read_bytes())['ok']
