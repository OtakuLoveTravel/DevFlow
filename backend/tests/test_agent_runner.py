"""Runner 行为验证；不连接真实业务库、模型或桌面。"""
import asyncio
import copy
import json
import subprocess
from pathlib import Path

import pytest


def run(value):
    return asyncio.run(value)


@pytest.mark.parametrize('denied,stage', [('config', 'config'), ('key', 'validation'), ('lock', 'state_lock')])
def test_cli_reports_local_permission_denial_without_exposing_key(setup_runner, monkeypatch, capsys, denied, stage):
    """本地拒绝必须给出可恢复诊断，不能报成平台失权或泄露凭证。"""
    import errno
    import importlib.util
    import sys

    r, _, repo, _ = setup_runner
    config_path = repo.parent / 'config.json'
    config_path.write_text(json.dumps(r.config))
    targets = {'config': config_path, 'key': Path(r.config['token_file']),
               'lock': Path(r.config['state_dir']) / 'runner.lock'}
    before = (Path(r.config['state_dir']) / 'state.json')
    original = before.read_bytes() if before.exists() else None
    spec = importlib.util.spec_from_file_location('runner_cli', Path(__file__).resolve().parents[2] / 'scripts/codex_runner.py')
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    path_open = Path.open

    def denied_open(path, *args, **kwargs):
        if path == targets[denied]:
            raise PermissionError(errno.EACCES, 'sensitive-test-token', str(path))
        return path_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'open', denied_open)
    monkeypatch.setattr(sys, 'argv', ['codex_runner.py', '--config', str(config_path), 'status'])
    assert cli.main() == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result['code'] == 'LOCAL_PERMISSION_DENIED'
    assert result['stage'] == stage
    assert result['errno'] == 13
    assert result['requires_client_approval'] is True
    assert 'sensitive-test-token' not in output and 'test-token' not in output
    assert (before.read_bytes() if before.exists() else None) == original


@pytest.fixture
def setup_runner(tmp_path):
    from task_center.agent_runner.runner import Runner
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-b', 'master', str(repo)], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(repo), 'remote', 'add', 'origin', 'https://git.example/repo.git'], check=True)
    config = {'user_id':'u1','mcp_url':'http://127.0.0.1:8000/mcp', 'token_file':str(tmp_path/'key'),
              'state_dir':str(tmp_path/'state'), 'projects':{'p1':{'directory':str(repo),'codex_project_id':'desktop-p1'}},
              'controller_directory':str(repo), 'controller_project_id':'controller'}
    (tmp_path/'key').write_text('test-token')
    (tmp_path/'key').chmod(0o600)
    task = {'id':'t1','number':'TC-1','title':'开发任务','project_id':'p1','assignee_id':'u1',
            'status':'todo','version':1,'execution_mode':'standard','fields':{},'progress':0,
            'ai_execution_confirmed':True,'ai_instructions':'仅修改指定业务模块，按人工说明完成回归测试并提交验证证据。',
            'execution_context':{'local_directory':str(repo),'git_url':'https://git.example/repo.git','git_branch':'master'},
            'allowed_actions':['claim_task'],'execution_lease':None}

    class Platform:
        def __init__(self):
            self.task=copy.deepcopy(task);self.calls=[];self.lost=False;self.timeout=False
        async def call(self,name,args):
            self.calls.append((name,copy.deepcopy(args)))
            if name=='list_my_tasks':
                return {'items':[copy.deepcopy(self.task)] if self.task['status'] in args['status'] else [],'next_cursor':None}
            if name=='get_task':return copy.deepcopy(self.task)
            if self.timeout:
                self.timeout=False
                raise TimeoutError('simulated')
            if name=='claim_task':
                self.task.update(status='in_progress',version=2)
                self.task['execution_lease']={'owned_by_me':True,'lease_id':'l1','lease_version':1,'expires_at':'2099-01-01T00:00:00+00:00'}
                return {'task_id':'t1','status':'in_progress','version':2,'lease_id':'l1','lease_version':1,'expires_at':'2099-01-01T00:00:00+00:00'}
            if name=='renew_claim':return {'lease_id':'l1','lease_version':args['lease_version']+1,'expires_at':'2099-01-01T00:00:00+00:00'}
            if name=='update_progress':
                self.task['version']+=1
                return {'task_id':'t1','version':self.task['version'],'status':'in_progress'}
            if name=='release_claim':
                self.task['execution_lease']=None
                return {'active':False}
            if name=='submit_result':
                self.task.update(status='pending_review',version=self.task['version']+1)
                return {'task_id':'t1','version':self.task['version'],'status':'pending_review','delivery_id':'d1'}
            raise AssertionError(name)
    platform=Platform(); clock=[1000.0]
    runner=Runner(config,platform,now=lambda:clock[0])
    return runner,platform,repo,clock


def test_scan_claims_once_and_binds_explicit_project(setup_runner):
    r,p,repo,_=setup_runner
    first=run(r.scan())
    dispatch=first['dispatches'][0]
    assert dispatch['target']=={'type':'project','projectId':'desktop-p1','environment':{'type':'local'}}
    assert str(repo) in dispatch['prompt']
    assert dispatch['title'] == '开发任务'
    assert dispatch['task_id'] == 't1'  # 编号只影响展示，内部绑定不丢失。
    assert run(r.scan())['dispatches']==[]
    assert len([c for c in p.calls if c[0]=='claim_task'])==1


@pytest.mark.parametrize('changes',[
    {'status':'draft'}, {'status':'pending_review'}, {'assignee_id':'other'},
    {'assignee_id':None}, {'execution_mode':'remote'}, {'fields':{'agent_execution_allowed':False}},
    {'project_id':'unknown'}, {'allowed_actions':[]}, {'ai_execution_confirmed':False}, {'ai_instructions':''},
])
def test_ineligible_tasks_do_not_start(setup_runner,changes):
    r,p,_,_=setup_runner;p.task.update(changes)
    assert run(r.scan())['dispatches']==[]
    assert not any(n=='claim_task' for n,_ in p.calls)


@pytest.mark.parametrize('problem',['missing','outside','wrong_remote','wrong_branch','dirty'])
def test_invalid_workspace_never_claimed(setup_runner,problem):
    r,p,repo,_=setup_runner
    if problem=='missing':p.task['execution_context']['local_directory']=''
    elif problem=='outside':p.task['execution_context']['local_directory']=str(repo.parent)
    elif problem=='wrong_remote':p.task['execution_context']['git_url']='https://git.example/other.git'
    elif problem=='wrong_branch':p.task['execution_context']['git_branch']='customer'
    else:(repo/'foreign.txt').write_text('他人改动')
    result=run(r.scan())
    assert result['dispatches']==[]
    assert result['issues']
    assert not any(n=='claim_task' for n,_ in p.calls)


def test_half_hour_reporting_uses_elapsed_time(setup_runner):
    r,p,repo,clock=setup_runner
    d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread-1'))
    before=len([n for n,a in p.calls if n=='update_progress'])
    clock[0]+=1799;run(r.supervise())
    assert len([n for n,a in p.calls if n=='update_progress'])==before
    clock[0]+=1;run(r.supervise())
    assert len([n for n,a in p.calls if n=='update_progress'])==before+1
    assert r.state['jobs']['t1']['thread_id']=='thread-1'


def test_lost_lease_stops_worker(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    p.task['execution_lease']=None
    run(r.supervise())
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))


def test_timeout_replays_identical_write_after_restart(setup_runner):
    from task_center.agent_runner.runner import Runner
    r,p,_,_=setup_runner;p.timeout=True
    run(r.scan())
    calls=[a for n,a in p.calls if n=='claim_task'];assert len(calls)==1
    restarted=Runner(r.config,p,now=r.now)
    run(restarted.supervise())
    retried=[a for n,a in p.calls if n=='claim_task']
    assert retried[0]==retried[1]
    assert restarted.state['jobs']['t1']['state']=='dispatch_uncertain'
    assert run(restarted.scan())['dispatches']==[]


def test_wrong_project_or_run_cannot_control_job(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    for directory,run_id in [(repo.parent,d['run_id']),(repo,'wrong')]:
        with pytest.raises(RunnerError):run(r.worker_check('t1',run_id,directory,'thread'))


def test_other_session_cannot_take_over(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread1'))
    with pytest.raises(RunnerError,match='THREAD_MISMATCH'):
        run(r.worker_check('t1',d['run_id'],repo,'thread2'))


def test_renewal_before_expiry(setup_runner):
    r,p,_,clock=setup_runner;run(r.scan())
    from datetime import datetime,timezone
    expires=datetime.fromtimestamp(clock[0]+299,timezone.utc).isoformat()
    r.state['jobs']['t1']['expires_at']=expires;p.task['execution_lease']['expires_at']=expires
    run(r.supervise())
    assert any(n=='renew_claim' for n,a in p.calls)


def test_cancelled_task_cannot_progress(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0];p.task['status']='cancelled'
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))


def test_same_repo_is_serialized(setup_runner):
    r,p,repo,_=setup_runner;r.config['max_parallel_tasks']=2;run(r.scan())
    first=copy.deepcopy(p.task)
    p.task.update(id='t2',number='TC-2',version=1,status='todo',execution_lease=None)
    original=p.call
    async def get_original(name,args):
        if name=='get_task' and args['task_id']=='t1':return first
        return await original(name,args)
    p.call=get_original
    assert run(r.scan())['dispatches']==[]


def test_pagination_drains_all_pages(setup_runner):
    r,p,_,_=setup_runner
    original=p.call
    async def pages(name,args):
        if name=='list_my_tasks':
            if 'draft' in args['status']:return {'items':[],'next_cursor':None}
            if not args.get('cursor'):return {'items':[],'next_cursor':'next'}
            return {'items':[copy.deepcopy(p.task)],'next_cursor':None}
        return await original(name,args)
    p.call=pages
    assert len(run(r.scan())['dispatches'])==1


def test_config_rejects_remote_http_and_unrestricted_key(tmp_path):
    from task_center.agent_runner.runner import validate_config,RunnerError
    key=tmp_path/'key';key.write_text('secret');key.chmod(0o644)
    config={'mcp_url':'http://public.example/mcp','token_file':str(key),'projects':{},'state_dir':str(tmp_path/'state')}
    with pytest.raises(RunnerError,match='HTTPS_REQUIRED'):validate_config(config)
    config['mcp_url']='https://public.example/mcp'
    with pytest.raises(RunnerError,match='KEY_PERMISSIONS'):validate_config(config)


def test_file_lock_rejects_concurrent_scans(tmp_path):
    from task_center.agent_runner.runner import state_lock,RunnerError
    with state_lock(tmp_path):
        with pytest.raises(RunnerError,match='RUNNER_BUSY'):
            with state_lock(tmp_path):pass


def test_submit_requires_real_commit_and_test_evidence(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread'))
    with pytest.raises(RunnerError,match='COMMIT_INVALID'):
        run(r.submit('t1',d['run_id'],repo,'thread',{'commit_sha':'0'*40,'summary':'完成','test_evidence':'test','file_ids':[]}))
    assert not any(n=='submit_result' for n,a in p.calls)


@pytest.mark.asyncio
async def test_official_sdk_connection_and_error_decoding(mcp_db):
    import httpx2
    from fastapi import FastAPI
    from task_center.entrypoints.mcp.server import create_mcp_app
    from task_center.agent_runner.client import connect,PlatformError
    app=FastAPI();mcp_app=create_mcp_app();app.mount('/mcp',mcp_app)
    async with mcp_app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),headers={'Authorization':'Bearer '+mcp_db['token']}) as http:
            async with connect('http://testserver/mcp',mcp_db['token'],http_client=http) as client:
                projects=await client.call('list_projects',{'limit':100})
                assert [p['id'] for p in projects['items']]==['p1']
                with pytest.raises(PlatformError,match='NOT_FOUND'):
                    await client.call('get_task',{'task_id':'nonexistent'})


from test_mcp import mcp_db  # noqa: E402,F401 shared isolated platform fixture


def commit(repo, message='任务：实现测试变更'):
    (repo/'feature.txt').write_text(message)
    subprocess.run(['git','-C',str(repo),'add','feature.txt'],check=True)
    subprocess.run(['git','-C',str(repo),'-c','user.name=测试','-c','user.email=test@example.local','commit','-m',message],check=True,capture_output=True)
    return subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()


def test_submit_round_trip_and_does_not_redispatch_review(setup_runner):
    r,p,repo,_=setup_runner;commit(repo,'初始：建立测试')
    d=run(r.scan())['dispatches'][0]
    sha=commit(repo)
    result=run(r.submit('t1',d['run_id'],repo,'thread',{'commit_sha':sha,'summary':'完成','test_evidence':'实际验证记录',
        'verification_rounds':[{'command':'pytest','exit_code':0,'result':'passed'},{'command':'git diff --check','exit_code':0,'result':'passed'}]}))
    assert result['status']=='pending_review'
    assert r.state['jobs']['t1']['commit_sha']==sha
    assert run(r.scan())['dispatches']==[]


def test_changed_directory_stops_existing_worker(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    p.task['execution_context']['local_directory']=str(repo.parent)
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))


def test_own_progress_is_not_a_requirement_change(setup_runner):
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.progress('t1',d['run_id'],repo,'thread',40,'已完成部分实现'))
    result=run(r.worker_check('t1',d['run_id'],repo,'thread'))
    assert not result['requirements_changed']


def test_read_material_and_upload_are_lease_bound(setup_runner):
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    original=p.call
    async def files(name,args):
        if name=='get_file_text':return {'text':'授权材料','next_cursor':None}
        if name=='prepare_upload':return {'upload_id':'upload1','upload_url':'/api/v1/agent/uploads/upload1','expires_at':'2099-01-01T00:00:00+00:00'}
        if name=='complete_upload':return {'file_id':'file1','ready':True}
        return await original(name,args)
    async def put(url,content):
        assert url=='/api/v1/agent/uploads/upload1'
        assert content==b'evidence'
    p.call=files;p.put=put
    p.task['files']=[{'id':'source1'}]
    assert run(r.read_file('t1',d['run_id'],repo,'thread','source1'))['text']=='授权材料'
    f=repo/'.agent-tmp'/'test.txt';f.parent.mkdir();f.write_bytes(b'evidence')
    assert run(r.upload('t1',d['run_id'],repo,'thread',f))['file_id']=='file1'


def test_read_file_rejects_unlisted_file(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    with pytest.raises(RunnerError,match='FILE_NOT_LISTED'):
        run(r.read_file('t1',d['run_id'],repo,'thread','foreign-file'))


def test_lost_thread_quarantines_repository_until_explicit_recovery(setup_runner):
    r,p,repo,_=setup_runner;r.config['max_parallel_tasks']=2;d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread'))
    first=copy.deepcopy(p.task);first.update(status='cancelled',execution_lease=None)
    p.task.update(id='t2',number='TC-2',status='todo',version=1,execution_lease=None)
    original=p.call
    async def tasks(name,args):
        if name=='get_task' and args['task_id']=='t1':return first
        return await original(name,args)
    p.call=tasks
    assert run(r.scan())['dispatches']==[]
    assert r.state['jobs']['t1']['state']=='lost'


def test_recovery_requires_confirmation_and_retains_history(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.block('t1',d['run_id'],repo,'thread','等待人工决策'))
    with pytest.raises(RunnerError,match='STOP_CONFIRMATION_REQUIRED'):
        run(r.recover('t1',d['run_id'],False))
    p.task['execution_lease']=None
    run(r.recover('t1',d['run_id'],True))
    assert r.state['history'][0]['run_id']==d['run_id']
    assert run(r.scan())['dispatches'][0]['run_id']!=d['run_id']


def test_upload_does_not_overwrite_lease_expiry(setup_runner):
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    before=r.state['jobs']['t1']['expires_at'];original=p.call
    async def prepare(name,args):
        if name=='prepare_upload':return {'upload_id':'x','expires_at':'2098-01-01T00:00:00+00:00','upload_url':'/api/v1/agent/uploads/x'}
        return await original(name,args)
    p.call=prepare
    run(r.write(r.state['jobs']['t1'],'prepare_upload',{'task_id':'t1','lease_id':'l1','filename':'x','size':1,'sha256':'a'*64,'content_type':'text/plain'}))
    assert r.state['jobs']['t1']['expires_at']==before


def test_supervisor_is_bound_to_controller_project(tmp_path):
    import importlib.util
    spec=importlib.util.spec_from_file_location('supervisor',Path(__file__).resolve().parents[2]/'scripts/codex_supervisor.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    result=module.service_plist('/python','/runner.py',tmp_path/'config.json',{'controller_directory':'/explicit/project'})
    assert result['WorkingDirectory']=='/explicit/project'
    assert result['ProgramArguments']==['/python','/runner.py','--config',str(tmp_path/'config.json')]
    assert result['KeepAlive'] is True


def test_revoked_access_stops_and_can_archive_confirmed_worker(setup_runner):
    from task_center.agent_runner.client import PlatformError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread'))
    original=p.call
    async def revoked(name,args):
        if name=='get_task':raise PlatformError('NOT_FOUND')
        return await original(name,args)
    p.call=revoked
    run(r.supervise())
    assert r.state['jobs']['t1']['state']=='lost'
    assert r.state['jobs']['t1']['quarantined'] is True
    assert run(r.recover('t1',d['run_id'],True))['recovered']
    assert not r.state['jobs']
    assert r.state['history'][0]['run_id']==d['run_id']


def test_local_branch_switch_stops_existing_worker(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    subprocess.run(['git','-C',str(repo),'symbolic-ref','HEAD','refs/heads/other'],check=True)
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))


def test_successful_submit_replay_retains_pending_review(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;d=run(r.scan())['dispatches'][0]
    run(r.worker_check('t1',d['run_id'],repo,'thread'))
    job=r.state['jobs']['t1']
    job['intent']={'name':'submit_result','args':{'request_id':'stable-submit','task_id':'t1','expected_version':job['version'],'lease_id':'l1','summary':'已完成'}}
    r.save()
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))
    assert job['state']=='pending_review'
    assert not job['quarantined']


def test_paused_runner_never_calls_platform(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner
    r.config['paused']=True
    assert run(r.scan())['paused'] is True
    assert run(r.supervise())['paused'] is True
    with pytest.raises(RunnerError,match='RUNNER_PAUSED'):
        run(r.worker_check('t1','run',repo,'thread'))
    assert p.calls==[]


def test_explicit_private_http_allowlist_does_not_allow_other_hosts(tmp_path):
    from task_center.agent_runner.runner import validate_config,RunnerError
    key=tmp_path/'key';key.write_text('test');key.chmod(0o600)
    c={'mcp_url':'http://10.20.30.40:8000/mcp','token_file':str(key),'projects':{},'insecure_http_hosts':['10.20.30.40']}
    validate_config(c)
    c['mcp_url']='http://other.example/mcp'
    with pytest.raises(RunnerError,match='HTTPS_REQUIRED'):validate_config(c)


def test_paused_recovery_does_not_replay_pending_claim(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner
    r.state['jobs']['t1']={'task_id':'t1','run_id':'run','state':'claiming','intent':{'name':'claim_task','args':{'task_id':'t1','request_id':'pending','expected_version':1}},'directory':str(repo)}
    r.config['paused']=True
    with pytest.raises(RunnerError,match='RUNNER_PAUSED'):run(r.recover('t1','run',True))
    assert p.calls==[]
    assert r.state['jobs']['t1']['intent']['args']['request_id']=='pending'


@pytest.mark.parametrize('capacity',[0,7,True,2.5,'6'])
def test_parallel_capacity_outside_one_to_six_is_rejected(setup_runner,capacity):
    from task_center.agent_runner.runner import validate_config,RunnerError
    r,_,_,_=setup_runner;r.config['max_parallel_tasks']=capacity
    with pytest.raises(RunnerError,match='PARALLEL_LIMIT_INVALID'):validate_config(r.config)


def evidence(sha):
    return {'commit_sha':sha,'summary':'完成实现','test_evidence':'两轮实际验证结果',
            'verification_rounds':[{'command':'pytest','exit_code':0,'result':'通过'},{'command':'git diff --check','exit_code':0,'result':'通过'}]}


def test_scan_reconciles_local_finish_once_before_new_work(setup_runner):
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    sha=commit(repo);result=run(r.finish('t1',d['run_id'],repo,'thread',evidence(sha)))
    assert result['state']=='ready_to_submit'
    assert not any(n=='submit_result' for n,_ in p.calls)
    result=run(r.scan())
    assert result['submitted'][0]['task_id']=='t1'
    assert r.state['jobs']['t1']['state']=='pending_review'
    assert not r.state['jobs']['t1']['quarantined']
    assert run(r.scan())['submitted']==[]
    assert len([n for n,a in p.calls if n=='submit_result'])==1


def test_local_finish_works_without_platform_connection(setup_runner):
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    sha=commit(repo);r.platform=None
    run(r.finish('t1',d['run_id'],repo,'thread',evidence(sha)))
    from task_center.agent_runner.runner import Runner
    restored=Runner(r.config,p,now=r.now)
    assert run(restored.scan())['submitted'][0]['task_id']=='t1'


def test_ready_worker_cannot_resume_code_operations(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    run(r.finish('t1',d['run_id'],repo,'thread',evidence(commit(repo))))
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'thread'))


@pytest.mark.parametrize('problem',['dirty','new_commit','requirement','paused'])
def test_scan_never_submits_invalid_finished_work(setup_runner,problem):
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    run(r.finish('t1',d['run_id'],repo,'thread',evidence(commit(repo))))
    if problem=='dirty':(repo/'foreign.txt').write_text('外部修改')
    elif problem=='new_commit':commit(repo,'其他：外部提交')
    elif problem=='requirement':p.task['acceptance_criteria']='新标准'
    else:r.config['paused']=True
    result=run(r.scan())
    assert not result.get('submitted')
    assert not any(n=='submit_result' for n,a in p.calls)
    assert r.state['jobs']['t1']['quarantined']


def test_submit_timeout_is_replayed_by_next_scan_with_same_id(setup_runner):
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    run(r.finish('t1',d['run_id'],repo,'thread',evidence(commit(repo))))
    p.timeout=True
    assert run(r.scan())['submitted']==[]
    first=[a for n,a in p.calls if n=='submit_result'][0]
    result=run(r.scan())
    assert result['submitted'][0]['task_id']=='t1'
    assert [a for n,a in p.calls if n=='submit_result'][1]==first


def test_non_documents_serialize_across_repositories(setup_runner):
    r,p,repo,_=setup_runner
    tasks={}
    for i in range(7):
        directory=repo.parent/('project'+str(i));directory.mkdir()
        subprocess.run(['git','init','-b','master',str(directory)],check=True,capture_output=True)
        subprocess.run(['git','-C',str(directory),'remote','add','origin','https://git.example/repo.git'],check=True)
        t=copy.deepcopy(p.task);t.update(id='task'+str(i),project_id='project'+str(i))
        t['execution_context']['local_directory']=str(directory);tasks[t['id']]=t
        r.config['projects'][t['project_id']]={'directory':str(directory),'codex_project_id':'desktop'+str(i)}
    async def multiple(name,args):
        p.calls.append((name,copy.deepcopy(args)))
        if name=='list_my_tasks':return {'items':[copy.deepcopy(t) for t in tasks.values() if t['status'] in args['status']],'next_cursor':None}
        t=tasks[args['task_id']]
        if name=='get_task':return copy.deepcopy(t)
        if name=='claim_task':
            t.update(status='in_progress',version=2)
            t['execution_lease']={'owned_by_me':True,'lease_id':'lease-'+t['id'],'lease_version':1,'expires_at':'2099-01-01T00:00:00+00:00'}
            return {**t['execution_lease'],'version':2,'status':'in_progress'}
        raise AssertionError(name)
    p.call=multiple
    assert len(run(r.scan())['dispatches'])==1
    assert run(r.scan())['dispatches']==[]
    assert len([1 for n,a in p.calls if n=='claim_task'])==1


def test_quarantined_tasks_still_count_toward_capacity(setup_runner):
    r,p,repo,_=setup_runner
    r.state['jobs']={str(i):{'task_id':str(i),'state':'lost','quarantined':True,'directory':'/old/'+str(i)} for i in range(6)}
    assert run(r.scan())['dispatches']==[]
    assert not any(n=='claim_task' for n,a in p.calls)


def test_finish_rejects_incomplete_evidence_and_preserves_worker(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r,p,repo,_=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    e=evidence(commit(repo));e.update(verification_rounds=[],test_evidence='')
    with pytest.raises(RunnerError,match='VERIFICATION_REQUIRED'):run(r.finish('t1',d['run_id'],repo,'thread',e))
    assert r.state['jobs']['t1']['state']=='running'
    assert not any(n=='submit_result' for n,a in p.calls)


def test_finished_before_runtime_deadline_is_submitted_after_deadline(setup_runner):
    r,p,repo,clock=setup_runner;commit(repo,'初始：基线')
    d=run(r.scan())['dispatches'][0];run(r.worker_check('t1',d['run_id'],repo,'thread'))
    clock[0]+=14399;run(r.finish('t1',d['run_id'],repo,'thread',evidence(commit(repo))))
    clock[0]+=2
    assert run(r.scan())['submitted'][0]['task_id']=='t1'
    assert not any(n=='release_claim' for n,a in p.calls)


def test_exception_group_reports_underlying_authorization_code():
    from task_center.agent_runner.client import PlatformError
    from task_center.agent_runner.runner import Runner
    error=ExceptionGroup('transport cleanup',[ExceptionGroup('inner',[PlatformError('UNAUTHENTICATED')])])
    assert Runner.error_code(error)=='UNAUTHENTICATED'


@pytest.mark.asyncio
async def test_connection_identity_preflight_exposes_401_without_key_leak():
    import httpx2
    from task_center.agent_runner.client import connect,PlatformError
    calls=[]
    def reject(request):
        calls.append(request.url.path)
        assert request.headers['x-agent-account']=='%E6%88%90%E5%91%98%E7%94%B2'
        return httpx2.Response(401,json={'code':'UNAUTHENTICATED','message':'invalid private-secret'})
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(reject)) as http:
        with pytest.raises(PlatformError,match='^UNAUTHENTICATED$') as error:
            async with connect('http://testserver/mcp','private-secret',http_client=http,account_name='成员甲'):pass
        assert 'private-secret' not in str(error.value)
    assert calls==['/api/v1/agent-subscription/profile']


def test_runner_dispatches_and_keeps_secondary_executor_task(setup_runner):
    r,p,repo,_=setup_runner;p.task.update(assignee_id='primary',collaborator_ids=['u1'])
    result=run(r.scan());assert len(result['dispatches'])==1
    d=result['dispatches'][0]
    assert run(r.worker_check('t1',d['run_id'],repo,'shared-thread'))['ok']
    p.task['collaborator_ids']=[]
    from task_center.agent_runner.runner import RunnerError
    with pytest.raises(RunnerError,match='EXECUTION_STOPPED'):
        run(r.worker_check('t1',d['run_id'],repo,'shared-thread'))


def test_customer_without_branch_is_not_claimed(setup_runner):
    r,p,_,_=setup_runner
    p.task['execution_context'].update(customer_id='c',git_branch='')
    result=run(r.scan())
    assert result['issues']==[{'task_id':'t1','code':'CUSTOMER_BRANCH_MISSING'}]
    assert not result['dispatches'] and not any(n=='claim_task' for n,_ in p.calls)


@pytest.mark.parametrize('status,body,expected,retry', [
    (400, {'code':'FILE_REJECTED'}, 'FILE_REJECTED', False),
    (429, {}, 'RATE_LIMITED', True),
    (503, {'code':'private response body'}, 'HTTP_503', True),
])
def test_upload_error_exposes_only_safe_code(status, body, expected, retry):
    import httpx2
    from task_center.agent_runner.client import MCPClient, PlatformError
    class Transport:
        async def put(self, url, content):
            return httpx2.Response(status, json=body)
    client = MCPClient(None, Transport(), 'https://example.org/mcp')
    with pytest.raises(PlatformError) as error:
        run(client.put('/api/v1/agent/uploads/id', b'evidence'))
    assert error.value.code == expected and error.value.retryable == retry


@pytest.mark.parametrize('code', ['VERSION_CONFLICT', 'LEASE_CONFLICT', 'DEPENDENCY_BLOCKED',
                                  'CONTROL_PENDING', 'DEVICE_BUSY', 'HUMAN_REQUIRED', 'CONCURRENCY_LIMIT'])
def test_rejected_claim_does_not_lock_the_next_task(setup_runner, code):
    from task_center.agent_runner.client import PlatformError
    runner, platform, _, _ = setup_runner
    original = platform.call
    async def call(name, args):
        if name == 'claim_task' and args['task_id'] == 't1':
            raise PlatformError(code)
        if name == 'list_my_tasks' and 'todo' in args['status']:
            return {'items': [platform.task, {**platform.task, 'id': 't2'}]}
        if name == 'get_task':
            return {**platform.task, 'id': args['task_id']}
        return await original(name, args)
    platform.call = call
    result = run(runner.scan())
    assert result['issues'] == [{'task_id': 't1', 'code': code}]
    assert [d['task_id'] for d in result['dispatches']] == ['t2']
    assert set(runner.state['jobs']) == {'t2'}


def test_uncertain_claim_keeps_original_request(setup_runner):
    from task_center.agent_runner.client import PlatformError
    runner, platform, _, _ = setup_runner
    original = platform.call
    async def call(name, args):
        if name == 'claim_task':
            raise PlatformError('RUN_RESERVED', retryable=True)
        return await original(name, args)
    platform.call = call
    assert not run(runner.scan())['dispatches']
    job = runner.state['jobs']['t1']
    assert job['quarantined'] and job['intent']['args']['request_id']


@pytest.mark.parametrize('code', ['CONTROL_PENDING','DEVICE_BUSY','CONCURRENCY_LIMIT','DEPENDENCY_BLOCKED'])
def test_directed_claim_waits_for_temporary_obstacles(setup_runner, code):
    from task_center.agent_runner.client import PlatformError
    runner, platform, _, _ = setup_runner
    runner.state['device_key'] = 'a' * 32
    platform.task['dispatch'] = {'available':True, 'run_request_id':'waiting'}
    original = platform.call
    async def call(name, args):
        if name == 'claim_task':
            raise PlatformError(code)
        return await original(name, args)
    platform.call = call
    result = run(runner.scan())
    assert result['issues'] == [{'task_id':'t1','code':code}]
    assert not runner.state['jobs']
    assert not any(n=='report_preflight' for n,_ in platform.calls)
    platform.call = original
    assert run(runner.scan())['dispatches'][0]['task_id']=='t1'


def test_directed_report_error_does_not_interrupt_scan(setup_runner):
    from task_center.agent_runner.client import PlatformError
    runner, platform, _, _ = setup_runner
    runner.state['device_key'] = 'a' * 32
    original = platform.call
    async def call(name, args):
        if name == 'list_my_tasks' and 'todo' in args['status']:
            invalid = {**platform.task, 'id':'unmapped', 'project_id':'unmapped',
                       'dispatch':{'available':True,'run_request_id':'stale'}}
            return {'items':[invalid, platform.task]}
        if name == 'report_preflight':
            raise PlatformError('RUN_NOT_FOUND')
        return await original(name, args)
    platform.call = call
    result = run(runner.scan())
    assert [d['task_id'] for d in result['dispatches']] == ['t1']
    assert any(i['code']=='RUN_NOT_FOUND' for i in result['issues'])
