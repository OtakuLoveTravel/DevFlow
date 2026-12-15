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
def test_offline_check_requires_repo_schedule_and_actual_fresh_scan(installed,tmp_path,monkeypatch):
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
    assert setup.check(root)=='WORKSPACE_NOT_REPO_ROOT'
    subprocess.run(['git','init','-b','master',str(repo)],check=True)
    assert setup.check(root)=='GIT_REMOTE_MISSING'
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
    for age,code in [(2200,'SCAN_STALE'),(2,'STARTUP_OK')]:
        state.write_text(json.dumps(dict(schema=1,jobs={},last_scan_at=time.time()-age,observed={'issues':[]})))
        assert setup.check(root)==code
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
    setup.register(root/'python.exe',script,root/'config.json')
    args,kwargs=calls[-1]
    assert 'Register-ScheduledTask' in args[-1] and '-AtLogOn' in args[-1] and '-RunLevel Limited' in args[-1]
    assert str(script) not in args[-1] and str(script) in kwargs['env']['DEVFLOW_ARGS']
