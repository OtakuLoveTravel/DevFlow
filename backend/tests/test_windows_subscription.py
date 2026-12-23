"""Exercise the distributed client without contacting a real platform."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from test_subscription_setup import module, resources
from task_center.agent_subscription import bootstrap_bytes, bundle_bytes
from task_center.agent_runner.runner import RunnerError, state_lock


def test_bootstrap_is_standalone_and_matches_installed_copy(tmp_path):
    path = tmp_path/'subscribe.py'
    path.write_bytes(bootstrap_bytes())
    with zipfile.ZipFile(io.BytesIO(bundle_bytes())) as archive:
        assert archive.read('devflow-subscription/scripts/subscribe.py') == path.read_bytes()
        assert 'devflow-subscription/scripts/check_client.py' in archive.namelist()
    subprocess.run([sys.executable,'-I','-S',str(path),'--help'],check=True,capture_output=True)


def test_windows_schedule_uses_powershell_for_scan_render_and_both_bindings(tmp_path,monkeypatch):
    m=module()
    key,manifest,profile=resources(tmp_path)
    target=tmp_path/"研发 O'Brien"/'devflow-subscription'
    c=m.personal_config(manifest,profile,'成员甲',key,target,{'p1':{'directory':str(tmp_path),'codex_project_id':'desktop'}})
    monkeypatch.setattr(m.sys,'platform','win32')
    prompt=m.schedule_descriptor(c,target/'config.json',target)['prompt'].replace('\\','/')
    assert prompt.count("Scripts/python.exe'") == 8
    assert prompt.count("& '") == 8 and "O''Brien" in prompt
    assert "O''Brien/devflow-subscription/config.json' wait-completion" in prompt
    assert "O''Brien/devflow-subscription/config.json' scan --completion" in prompt
    assert prompt.count('fresh-rework --task') == 1
    assert prompt.count('scan --projects-stdin') == 2
    assert prompt.count('attach --task') == 2 and 'send_message_to_thread' in prompt
    assert "context.py' --render" in prompt and 'bin/python' not in prompt


def test_update_preserves_lock_venv_and_recovers_from_busy_file(tmp_path,monkeypatch):
    m=module()
    target=tmp_path/'devflow-subscription'
    state=target/'personal/state'
    venv=target/'runtime/.venv'
    venv.mkdir(parents=True)
    (venv/'keep').write_bytes(b'original')
    source=tmp_path/'download'
    source.mkdir()
    for name in ['one','two']:
        (source/name).write_bytes(b'new')
        (target/name).write_bytes(b'old')
    original=os.replace
    attempts=[]
    def busy(src,dest):
        attempts.append(dest)
        if len(attempts)==2:
            raise PermissionError
        original(src,dest)
    with state_lock(state):
        with monkeypatch.context() as mp:
            mp.setattr(os,'replace',busy)
            with pytest.raises(PermissionError):
                m.update_windows_files(source,target,state,tmp_path/'backup')
        assert all((target/name).read_bytes()==b'old' for name in ['one','two'])
        assert (venv/'keep').read_bytes()==b'original'
        assert not (state/'update.pending').exists()
        with pytest.raises(RunnerError,match='RUNNER_BUSY'):
            with state_lock(state):pass
    (state/'update.pending').touch()
    with pytest.raises(RunnerError,match='UPDATE_INCOMPLETE'):
        with state_lock(state):pass


def test_lock_without_posix_modules(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from task_center.agent_runner import portable
    calls=[]
    with (tmp_path/'lock').open('a') as file:
        monkeypatch.setattr(portable,'os',SimpleNamespace(name='nt'))
        monkeypatch.setitem(sys.modules,'msvcrt',SimpleNamespace(LK_NBLCK=2,locking=lambda *args:calls.append(args)))
        portable.lock_runner(file)
        assert calls==[(file.fileno(),2,1)]


def test_cli_status_with_bom_and_non_ascii_paths(tmp_path):
    if os.name=='nt':
        pytest.skip('Windows DACL and actual status are checked by check_client.py')
    target=tmp_path/'订阅 安装'
    with zipfile.ZipFile(io.BytesIO(bundle_bytes())) as archive:archive.extractall(target)
    root=target/'devflow-subscription'
    m=module()
    key,manifest,profile=resources(tmp_path)
    key.write_text('test-only',encoding='utf-8-sig')
    config=m.personal_config(manifest,profile,'成员甲',key,root,{'p1':{'directory':str(tmp_path),'codex_project_id':'desktop'}})
    path=target/'本人.json'
    path.write_text(json.dumps(config,ensure_ascii=False),encoding='utf-8-sig')
    result=subprocess.run([sys.executable,str(root/'runtime/scripts/codex_runner.py'),'--config',str(path),'status'],
                          capture_output=True,check=True,cwd=target)
    assert not json.loads(result.stdout)['paused'] and b'test-only' not in result.stdout


def test_update_never_sends_existing_key_to_a_different_server(tmp_path,monkeypatch,capsys):
    m=module()
    root=tmp_path/'devflow-subscription'
    root.mkdir()
    config=root/'config.json'
    config.write_text(json.dumps({'mcp_url':'https://original.example/mcp'}))
    (root/'.subscription.json').write_text(json.dumps({'config':str(config)}))
    monkeypatch.setattr(sys,'argv',['subscribe.py','--update','--home',str(tmp_path),
                                    '--subscription','https://other.example/agent-subscription'])
    monkeypatch.setattr(m,'fetch',lambda *args:pytest.fail('unexpected network access'))
    assert m.main()==1
    assert json.loads(capsys.readouterr().out)['code']=='INSTALL_IDENTITY_CONFLICT'
