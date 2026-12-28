"""个人订阅单次确认后的自动领取、续接、返工和送验。"""
import json

import pytest
from sqlalchemy import select

from task_center.agent_runner.runner import Runner
from task_center.core.errors import AppError
from task_center.devices import Device, timestamp
from task_center.entrypoints.mcp.models import TaskLease
from task_center.entrypoints.mcp.service import dispatch
from task_center.models import Delivery, Project, Task, UserWorkspace
from task_center.services import TaskService
from test_agent_runner import setup_runner, run, commit
from test_devices import call, register, client, KEY
from test_mcp import mcp_db, published_task
from test_worker_handoff import outcome, handoff


class Platform:
    tool_fields={'report_preflight':{'retryable'}}

    def __init__(self, token):
        self.token=token

    async def supports_devices(self):
        return True

    async def call(self, name, args):
        return dispatch(self.token,name,args)['data']


@pytest.mark.parametrize('obstacle',['dependency','blocked'])
def test_resuming_a_started_task_rechecks_current_blockers(mcp_db, obstacle):
    from task_center.models import TaskDependency
    task=published_task(mcp_db,title='不要绕开上游')
    previous=published_task(mcp_db,title='退回的上游')
    with mcp_db['factory']() as db:
        service=TaskService(db,mcp_db['alice'])
        row=service.action(task['id'],'start',dict(expected_version=task['version']))
        if obstacle=='dependency':
            db.add(TaskDependency(task_id=task['id'],depends_on_id=previous['id']))
            db.commit()
        else:
            row=service.action(task['id'],'progress',dict(expected_version=row['version'],blocked_reason='等客户'))
    args=dict(task_id=task['id'])
    token=mcp_db['token']
    info=dispatch(token,'get_task',args)['data']
    assert 'claim_task' not in info['allowed_actions']
    with pytest.raises(AppError) as error:
        call(token,'claim_task',expected_version=row['version'],**args)
    assert error.value.code==('TASK_BLOCKED' if obstacle=='blocked' else 'DEPENDENCY_BLOCKED')
    with mcp_db['factory']() as db:
        assert not db.scalar(select(TaskLease))


def test_wait_for_dependency_but_run_independent_work_in_the_same_project(mcp_db, setup_runner):
    from task_center.devices import RunRequest
    from task_center.models import TaskDependency
    local,_,repo,_=setup_runner
    local.config.update(worker_handoff=True,user_id='alice',max_parallel_tasks=1)
    runner=Runner(local.config,Platform(mcp_db['token']))
    commit(repo,'基线')
    parent,child,free = [published_task(mcp_db,title=name) for name in ('等客户','等前置','可以继续')]
    with mcp_db['factory']() as db:
        db.get(Project,'p1').git_url='https://git.example/repo.git'
        db.add(UserWorkspace(user_id='alice',project_id='p1',local_directory=str(repo)))
        db.add(TaskDependency(task_id=child['id'],depends_on_id=parent['id']))
        db.commit()
        service=TaskService(db,mcp_db['alice'])
        started=service.action(parent['id'],'start',dict(expected_version=parent['version']))
        blocked=service.action(parent['id'],'progress',dict(expected_version=started['version'],blocked_reason='等客户'))
    device=run(runner.device_heartbeat())
    plugin=client(mcp_db,dispatcher=True)
    waiting=call(plugin,'request_run',task_id=child['id'],expected_version=child['version'],device_id=device['id'])
    call(plugin,'request_run',task_id=free['id'],expected_version=free['version'],device_id=device['id'])
    with mcp_db['factory']() as db:
        db.get(RunRequest,waiting['id']).expires_at=timestamp(60)
        db.commit()
    runner=Runner(local.config,Platform(mcp_db['token']))
    scan=run(runner.scan())
    assert not scan['issues']
    launch,=scan['dispatches']
    assert launch['task_id']==free['id']
    with mcp_db['factory']() as db:
        row=db.get(RunRequest,waiting['id'])
        assert row.status=='pending' and not row.reason and row.expires_at>timestamp(40*60)
        submitted=TaskService(db,mcp_db['alice']).action(parent['id'],'submit',
            dict(expected_version=blocked['version'],summary='客户已确认'))
    run(runner.attach(free['id'],launch['run_id'],'project-thread'))
    job=runner.state['jobs'][free['id']]
    outcome(runner.handoff_root(job),commit(repo,free['title']),thread_id='project-thread',
            verification_rounds=[],delivery_review='')
    assert not run(runner.scan(completion=True))['dispatches']
    with mcp_db['factory']() as db:
        delivery=db.scalar(select(Delivery).where(Delivery.task_id==parent['id']))
        TaskService(db,mcp_db['admin']).action(parent['id'],'accept',
            dict(expected_version=submitted['version'],delivery_id=delivery.id))
    assert [d['task_id'] for d in run(runner.scan())['dispatches']]==[child['id']]
    assert not run(runner.scan())['dispatches']


@pytest.mark.parametrize('directed',[True,False])
def test_five_jobs_open_one_session_per_submission_in_queue_order(mcp_db,setup_runner,directed):
    local,_,repo,_=setup_runner
    local.config.update(worker_handoff=True,user_id='alice')
    runner=Runner(local.config,Platform(mcp_db['token']))
    commit(repo,'基线')
    with mcp_db['factory']() as db:
        db.get(Project,'p1').git_url='https://git.example/repo.git'
        db.add(UserWorkspace(user_id='alice',project_id='p1',local_directory=str(repo)))
        db.commit()
    # 反向创建并把最紧急的一项排在最后，验证指定顺序优先于普通排序。
    tasks=[published_task(mcp_db,title=f'第 {i} 项',due_date=f'2027-01-0{i}',priority='urgent' if i==5 else 'low')
           for i in range(5,0,-1)][::-1]
    device=run(runner.device_heartbeat())
    if directed:
        plugin=client(mcp_db,dispatcher=True)
        for task in tasks:
            call(plugin,'request_run',task_id=task['id'],expected_version=task['version'],device_id=device['id'])
    else:
        tasks.insert(0,tasks.pop())  # 自动领取先取紧急项，其余按截止日期。
    scan=run(runner.scan())
    regular=runner.state['last_regular_scan_at']
    runs=set()
    for n,task in enumerate(tasks):
        assert not scan['issues'],scan
        launch,=scan['dispatches']
        assert launch['task_id']==task['id'] and launch['target']['projectId']=='desktop-p1'
        assert launch['action']=='create' and not launch.get('thread_id') and launch['run_id'] not in runs
        runs.add(launch['run_id'])
        thread=f'project-thread-{n}'
        run(runner.attach(task['id'],launch['run_id'],thread))
        assert run(runner.scan(completion=True))['skipped']
        job=runner.state['jobs'][task['id']]
        outcome(runner.handoff_root(job),commit(repo,task['title']),thread_id=thread,
                verification_rounds=[],delivery_review='')
        # 两种时序交替出现。监督先完成送验，或等待进程先发现成果文件。
        if n%2==0:
            assert not run(runner.supervise())['issues']
        assert Runner.wait_completion(local.config,lambda _:pytest.fail('漏掉完成信号'))=='completion'
        runner=Runner(local.config,Platform(mcp_db['token']))
        scan=run(runner.scan(completion=True))
        assert [s['task_id'] for s in scan['submitted']]==[task['id']]
        assert runner.state['last_regular_scan_at']==regular
    assert not scan['issues'] and not scan['dispatches']
    assert Runner.wait_completion(local.config)=='idle'
    assert run(runner.scan(completion=True))['skipped']
    with mcp_db['factory']() as db:
        assert sorted(db.scalars(select(Delivery.task_id)))==sorted(t['id'] for t in tasks)
        assert all(t.status=='pending_review' for t in db.scalars(select(Task)))
        assert not db.scalar(select(TaskLease).where(TaskLease.active))


@pytest.mark.parametrize('race',['list','details','claim','replay'])
def test_occupied_workspace_waits_without_failing_or_quarantining(setup_runner,race):
    from task_center.agent_runner.client import PlatformError
    runner,platform,_,_=setup_runner
    runner.state['device_key']=KEY
    platform.task['dispatch']={'available':True,'run_request_id':'targeted'}
    if race=='replay':
        runner.state['jobs']['t1']={'state':'claiming','task_id':'t1','quarantined':True,
            'intent':{'name':'claim_task','args':{'task_id':'t1','request_id':'initial','run_request_id':'targeted'}}}
    original=platform.call

    async def call_with_race(name,args):
        if race=='list' and name=='list_my_tasks' and 'todo' in args['status']:
            return {'items':[{**platform.task,'execution_lease':{'owned_by_me':False}}]}
        if race=='details' and name=='get_task':
            return {**platform.task,'allowed_actions':[],'waiting_for_workspace':True}
        if race in ('claim','replay') and name=='claim_task':
            raise PlatformError('WORKSPACE_BUSY')
        assert name!='report_preflight'
        return await original(name,args)

    platform.call=call_with_race
    scan=run(runner.scan())
    assert not scan['issues'] and not scan['dispatches'] and not runner.state['jobs'],scan
    platform.call=original
    assert run(runner.scan())['dispatches'][0]['task_id']=='t1'


@pytest.mark.parametrize('directed',[True,False])
def test_one_confirmation_to_review_across_expired_lease(mcp_db,setup_runner,directed):
    local,_,repo,_=setup_runner
    local.config.update(worker_handoff=True,user_id='alice')
    runner=Runner(local.config,Platform(mcp_db['token']))
    task=published_task(mcp_db,type='development',human_confirm=False)
    ident=task['id']
    commit(repo,'基线')
    with mcp_db['factory']() as db:
        db.get(Project,'p1').git_url='https://git.example/repo.git'
        db.add(UserWorkspace(user_id='alice',project_id='p1',local_directory=str(repo)))
        db.commit()
        task=TaskService(db,mcp_db['alice']).action(ident,'set_ai_execution',
                       dict(expected_version=task['version'],ai_execution_confirmed=True,
                            ai_instructions='按本任务的描述和验收标准完成交付，验证后提交验收。'))
        assert task['ai_instructions']
    device=run(runner.device_heartbeat())
    with mcp_db['factory']() as db:
        if directed:
            db.get(Device,device['id']).mode='directed'
            db.commit()
    if directed:
        call(client(mcp_db,dispatcher=True),'request_run',task_id=ident,expected_version=task['version'],device_id=device['id'])
    result=run(runner.scan())
    assert len(result['dispatches'])==1,result
    job=runner.state['jobs'][ident]
    run(runner.attach(ident,job['run_id'],'thread'))
    outcome(runner.handoff_root(job),commit(repo),verification_rounds=[],delivery_review='')
    lease=job['lease_id']
    with mcp_db['factory']() as db:
        db.get(TaskLease,lease).expires_at=timestamp(-1)
        db.commit()
    runner=Runner(local.config,Platform(mcp_db['token']))
    supervised=run(runner.supervise())
    assert not supervised['issues'],supervised
    job=runner.state['jobs'][ident]
    assert job['state']=='pending_review' and job['thread_id']=='thread' and job['lease_id']!=lease
    assert not run(runner.scan())['dispatches']
    with mcp_db['factory']() as db:
        assert db.get(Task,ident).status=='pending_review'
        assert db.scalar(select(Delivery)).created_by=='alice'
        assert len(list(db.scalars(select(Delivery))))==1


@pytest.mark.parametrize('invalid',['active','released','other','wrong-key','revoked'])
def test_lease_resume_never_overrides_a_control_or_another_device(mcp_db,invalid):
    task=published_task(mcp_db)
    token=mcp_db['token']
    register(token)
    args=dict(task_id=task['id'],expected_version=task['version'],device_key=KEY)
    old=call(token,'claim_task',**args)
    args.update(expected_version=old['version'],resume_lease_id=old['lease_id'])
    with mcp_db['factory']() as db:
        lease=db.get(TaskLease,old['lease_id'])
        if invalid!='active':
            lease.expires_at=timestamp(-1)
        if invalid=='released':
            lease.active=False
        db.commit()
        if invalid=='revoked':
            TaskService(db,mcp_db['alice']).action(task['id'],'set_ai_execution',
                dict(expected_version=old['version'],ai_execution_confirmed=False))
    if invalid=='other':
        token=client(mcp_db)
        register(token)
    elif invalid=='wrong-key':
        args['device_key']='b'*32
    with pytest.raises(AppError):
        call(token,'claim_task',**args)
    with mcp_db['factory']() as db:
        assert db.scalar(select(TaskLease)).id==old['lease_id']


@pytest.mark.parametrize('kind',['ticket','requirement'])
def test_report_only_work_needs_no_git_or_manual_summary_duplication(setup_runner,kind,tmp_path):
    runner,p,_,_=setup_runner
    folder=tmp_path/'资料'
    folder.mkdir()
    runner.config.update(worker_handoff=True)
    runner.config['projects']={}
    p.task.update(type=kind,execution_context={'customer_id':'client','local_directory':str(folder)})
    result=run(runner.scan(desktop={folder:{'desktop-p1'}}))
    assert len(result['dispatches'])==1,result
    job=runner.state['jobs']['t1']
    assert job['execution_profile']=='report-output-v1'
    run(runner.attach('t1',job['run_id'],'thread'))
    root=runner.handoff_root(job)
    data=json.loads((root/'assignment.json').read_text())
    (root/'result.json').write_text(json.dumps(dict(status='completed',run_id=job['run_id'],thread_id='thread',
        requirements_sha256=data['requirements_sha256'],summary='已核对记录并列出处理方案')))
    result=run(runner.scan())
    assert result['submitted'] and not result['issues'],result
    receipt=next(args for name,args in p.calls if name=='submit_result')
    assert receipt['summary']=='已核对记录并列出处理方案'
    assert not receipt['test_evidence']


def test_return_creates_one_project_job_when_original_thread_is_unavailable(handoff):
    runner,p,repo,_,root=handoff
    outcome(root,commit(repo))
    assert run(runner.scan())['submitted']
    p.task.update(status='in_progress',execution_lease=None,returned_for_changes=True,
                  latest_delivery={'id':'d1','version':1,'reviews':[dict(result='reject',reason='补上空表校验')]})
    result=run(runner.scan(allow_rework=False))
    item,=result['dispatches']
    assert item['action']=='create' and 'thread_id' not in item
    assert item['target']['projectId']=='desktop-p1' and '补上空表校验' in item['prompt']
    assert not run(runner.scan())['dispatches']
    run(runner.attach('t1',item['run_id'],'new-thread'))
    outcome(runner.handoff_root(runner.state['jobs']['t1']),commit(repo,'补齐空表校验'),thread_id='new-thread')
    assert run(runner.scan())['submitted']


def test_code_review_requires_passing_last_check_and_allows_fixed_failure(handoff):
    runner,p,repo,_,root=handoff
    sha=commit(repo)
    checks=[dict(command='test',result='failure',exit_code=1)]
    outcome(root,sha,verification_rounds=checks)
    assert run(runner.supervise())['issues'][0]['code']=='VERIFICATION_FAILED'
    checkpoint=json.loads((root/'control.json').read_text())
    assert checkpoint['allowed'] and checkpoint['result_issue']=='VERIFICATION_FAILED'
    assert not any(name=='submit_result' for name,_ in p.calls)
    checks.append(dict(command='test',result='passed',exit_code=0))
    outcome(root,sha,verification_rounds=checks)
    assert run(runner.scan())['submitted']


def test_new_project_opens_by_personal_directory_and_only_claims_after_desktop_confirms(setup_runner,tmp_path):
    from io import BytesIO
    from task_center.agent_runner.projects import desktop_projects
    runner,p,repo,clock=setup_runner
    runner.config.update(worker_handoff=True,projects={})
    p.task.update(project_id='new',type='development',
        execution_context={'project_id':'new','local_directory':str(repo),'customer_id':'customer'})
    def catalog(*items):
        return desktop_projects(BytesIO(json.dumps({'projects':items}).encode()))
    project=dict(projectId='real-client-id',hostId='local',projectKind='local',path=str(repo))
    foreign=dict(project,hostId='remote',projectId='same-path-wrong-host')
    unrelated=dict(project,projectId='wrong-project',path=str(tmp_path),label=repo.name)
    opened=[]
    def show(path):
        opened.append(path)
        return 'opening'
    result=run(runner.scan(desktop=catalog(foreign,unrelated),open_project=show))
    assert result['project_requests']==[dict(directory=str(repo),status='opening')]
    assert not result['issues'] and not result['dispatches'] and not runner.state['jobs']
    assert not any(n=='claim_task' for n,_ in p.calls)
    assert run(runner.scan(desktop=catalog(),open_project=show))['project_requests'][0]['status']=='check_client'
    assert opened==[repo]
    result=run(runner.scan(desktop=catalog(foreign,unrelated,project),open_project=show))
    item,=result['dispatches']
    assert item['target']['projectId']=='real-client-id' and item['directory']==str(repo)
    assert item['action']=='create' and not result.get('project_requests')
    assert opened==[repo]
    assert not run(runner.scan(desktop=catalog(project),open_project=show))['dispatches']


def test_live_customer_directory_takes_priority_over_static_project(setup_runner,tmp_path):
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True)
    folder=tmp_path/'客户项目'
    folder.mkdir()
    p.task.update(type='document',execution_context={'local_directory':str(folder),'customer_id':'customer'})
    first=run(runner.scan())
    assert not first['dispatches'] and first['project_requests'][0]['directory']==str(folder)
    result=run(runner.scan(desktop={folder:{'customer-project'},repo:{'desktop-p1'}}))
    item,=result['dispatches']
    assert item['directory']==str(folder) and item['target']['projectId']=='customer-project'
    run(runner.attach('t1',item['run_id'],'thread'))
    assert not run(runner.supervise())['issues']


@pytest.mark.parametrize('client_name',['codebuddy','claude'])
def test_cli_uses_live_folder_without_ever_installing_a_project_list(setup_runner,client_name):
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True,client=client_name,projects={})
    p.task.update(type='development')
    item,=run(runner.scan())['dispatches']
    assert item['target']==dict(type='cli',client=client_name,directory=str(repo))


def test_multiple_roots_are_matched_by_path_and_never_by_name(setup_runner,tmp_path):
    from io import BytesIO
    from task_center.agent_runner.projects import desktop_projects
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True,projects={})
    local=dict(hostId='local',projectKind='local',path=str(tmp_path),rootPaths=[str(repo)])
    data=[dict(local,projectId='first'),dict(local,projectId='second')]
    desktop=desktop_projects(BytesIO(json.dumps(data).encode()))
    result=run(runner.scan(desktop=desktop))
    assert not result['dispatches'] and result['issues'][0]['code']=='CLIENT_PROJECT_AMBIGUOUS'
    assert not any(n=='claim_task' for n,_ in p.calls)
    data.append(dict(local,path=str(repo),projectId='direct'))
    direct=desktop_projects(BytesIO(json.dumps(data).encode()))
    item,=run(runner.scan(desktop=direct))['dispatches']
    assert item['target']['projectId']=='direct'


def test_open_workspace_uses_argument_vector_without_shell(monkeypatch,tmp_path):
    from task_center.agent_runner import projects
    from types import SimpleNamespace
    calls=[]
    directory=tmp_path/'需求文档 (验收) $HOME'
    directory.mkdir()
    monkeypatch.setattr(projects.sys,'platform','darwin')
    monkeypatch.setattr(projects.subprocess,'run',lambda args,**kwargs:
                        calls.append((args,kwargs)) or SimpleNamespace(returncode=0))
    assert projects.open_workspace(directory)=='opening'
    assert calls[0][0]==['/usr/bin/open','-g','-b','com.openai.codex',str(directory)] and not calls[0][1].get('shell')


@pytest.mark.parametrize('failure',['claim_timeout','local_write'])
def test_not_yet_dispatched_claim_recovers_exactly_once(setup_runner,monkeypatch,failure):
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True,projects={})
    desktop={repo:{'local'}}
    if failure=='claim_timeout':
        p.timeout=True
    else:
        def unavailable(*args):
            raise OSError('temporary')
        monkeypatch.setattr(runner,'handoff_json',unavailable)
    first=run(runner.scan(desktop=desktop))
    assert not first['dispatches'] and first['issues']
    ident=runner.state['jobs']['t1']['run_id']
    restarted=Runner(runner.config,p,now=runner.now)
    assert not run(restarted.supervise())['issues']
    assert list(restarted.completion_events())[0][1]=='dispatch_pending'
    waiting=run(restarted.scan(completion=True,desktop={}))
    assert not waiting['dispatches'] and waiting['project_requests'][0]['directory']==str(repo)
    recovered=run(restarted.scan(desktop={repo:{'refreshed'}}))
    dispatch,=recovered['dispatches']
    assert dispatch['run_id']==ident and dispatch['target']['projectId']=='refreshed'
    assert not run(restarted.scan(desktop=desktop))['dispatches']
    assert len({args['request_id'] for n,args in p.calls if n=='claim_task'})==1
    run(restarted.attach('t1',ident,'thread'))
    assert restarted.state['jobs']['t1']['state']=='running'


def test_complete_helper_uses_the_bound_thread_and_real_commit(handoff):
    import os
    from pathlib import Path
    import subprocess
    import sys
    import time
    runner,p,repo,clock,root=handoff
    clock[0]=time.time()
    runner.state['jobs']['t1']['started_at']=clock[0]
    assert not run(runner.supervise())['issues']
    script=Path(__file__).resolve().parents[2]/'skills/devflow-task-worker/scripts/context.py'

    def complete(**extra):
        proc=subprocess.run([sys.executable,'-S',str(script),'--complete'],cwd=repo,capture_output=True,
            env={**os.environ,'DEVFLOW_WORKER_ID':'thread'},input=json.dumps({'summary':'修正接口',**extra}).encode())
        return json.loads(proc.stdout)
    assert complete()['code']=='COMMIT_REQUIRED'
    assert complete(thread_id='unrelated')['code']=='RESULT_FIELDS_INVALID'
    assert complete(artifact_paths=['../outside'])['code']=='LOCAL_PATH_OUTSIDE_PROJECT'
    assert complete(verification_rounds=[{'command':'test','result':'failed','exit_code':1}])['code']=='VERIFICATION_FAILED'
    assert not (root/'result.json').exists()
    sha=commit(repo)
    assert complete(test_evidence='已回归')['recorded']
    result=json.loads((root/'result.json').read_text())
    assert result['thread_id']=='thread' and result['run_id']==root.name and result['commit_sha']==sha
    assert result['requirements_sha256']==json.loads((root/'assignment.json').read_text())['requirements_sha256']
    assert not run(runner.supervise())['issues']
    assert run(runner.scan())['submitted'][0]['task_id']=='t1'
    assert not run(runner.scan())['submitted']
    assert len([n for n,_ in p.calls if n=='submit_result'])==1


def test_subscription_follows_new_project_membership_without_reinstall(mcp_db,setup_runner):
    from task_center.entrypoints.mcp.service import issue_credential
    from task_center.models import ProjectMember, ProjectTeam
    local,_,repo,_=setup_runner
    local.config.update(worker_handoff=True,user_id='alice',projects={})
    with mcp_db['factory']() as db:
        account=issue_credential(db,mcp_db['admin'],dict(name='个人订阅',user_id='alice',project_ids=[],
            scopes=['tasks:read','tasks:create','tasks:claim','tasks:write','files:read','files:write','results:submit']))
    runner=Runner(local.config,Platform(account['token']))
    assert not run(runner.scan(desktop={}))['dispatches']
    with mcp_db['factory']() as db:
        db.add(Project(id='new',name='后续加入的项目'))
        db.flush()
        db.add_all([ProjectMember(project_id='new',user_id='alice',role='member'),
                    ProjectMember(project_id='new',user_id='admin',role='manager'),
                    ProjectTeam(project_id='new',team_id='team1'),
                    UserWorkspace(user_id='alice',project_id='new',local_directory=str(repo))])
        db.commit()
    task=published_task({**mcp_db,'token':account['token']},project_id='new',title='新增项目首次交付')
    other=Runner({**local.config,'state_dir':str(repo.parent/'restricted')},Platform(mcp_db['token']))
    restricted=run(other.scan(desktop={},open_project=lambda _:pytest.fail('不应访问未授权项目')))
    assert not restricted['dispatches'] and not restricted.get('project_requests')
    commit(repo,'基线')
    opened=[]
    waiting=run(runner.scan(desktop={},open_project=lambda path:opened.append(path) or 'opening'))
    assert opened==[repo] and not waiting['dispatches']
    assert not runner.state['jobs']
    result=run(runner.scan(desktop={repo:{'actual-new'}}))
    item,=result['dispatches']
    assert item['task_id']==task['id'] and item['target']['projectId']=='actual-new'
    job=runner.state['jobs'][item['task_id']]
    run(runner.attach(job['task_id'],job['run_id'],'thread'))
    outcome(runner.handoff_root(job),commit(repo),verification_rounds=[])
    assert not run(runner.supervise())['issues']
    assert job['state']=='pending_review'
    assert not local.config['projects']


@pytest.mark.parametrize('change',['ok','stale','replaced','outside','configured-remote'])
def test_plain_folder_development_requires_real_local_changes(setup_runner,tmp_path,monkeypatch,change):
    from task_center.agent_runner.worker import source_records
    from pathlib import Path
    runner,p,_,_=setup_runner
    runner.config.update(worker_handoff=True,projects={})
    folder=tmp_path/'新项目'
    folder.mkdir()
    # 即使 pytest 的临时基目录位于源码库中，这个子目录也是独立的普通项目。
    monkeypatch.setenv('GIT_CEILING_DIRECTORIES',str(tmp_path))
    source=folder/'code.py'
    source.write_text('original')
    context={'local_directory':str(folder)}
    if change=='configured-remote':
        context['git_url']='https://git.example/repo.git'
    p.task.update(type='development',execution_context=context)
    result=run(runner.scan(desktop={folder:{'plain'}}))
    if change=='configured-remote':
        assert not result['dispatches'] and not any(n=='claim_task' for n,_ in p.calls)
        return
    item,=result['dispatches']
    assert Path(item['directory'])==folder and item['target']['projectId']=='plain'
    job=runner.state['jobs']['t1']
    assert job['execution_profile']=='folder-v1'
    run(runner.attach('t1',job['run_id'],'thread'))
    root=runner.handoff_root(job)
    if change!='stale':
        source.write_text('updated')
    data={'changed_files':['code.py']}
    if change=='replaced':
        data['source_records']=source_records(folder,data['changed_files'],job['started_ns'])
        source.write_text('not verified')
    if change=='outside':
        data['changed_files']=['../another.py']
    outcome(root,'',**data)
    result=run(runner.scan())
    assert not (folder/'.git').exists()
    if change=='ok':
        assert result['submitted'] and not result['issues'],result
        sent=next(args for name,args in p.calls if name=='submit_result')
        assert 'code.py' not in sent['summary'] and not sent['file_ids']
    else:
        assert result['issues'] and not result['submitted']


@pytest.mark.parametrize('change',['untouched','overwritten','index-changed','committed','new-work'])
def test_previous_local_work_is_preserved_and_excluded_from_delivery(setup_runner,change):
    import subprocess
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True)
    commit(repo,'基线')
    staged=repo/'我的 文档.txt'
    staged.write_text('待提交')
    subprocess.run(['git','-C',str(repo),'add','--',staged.name],check=True)
    staged.write_text('未暂存')
    other=repo/'独立文件.txt'
    other.write_text('保留')
    item,=run(runner.scan())['dispatches']
    job=runner.state['jobs']['t1']
    root=runner.handoff_root(job)
    data=json.loads((root/'assignment.json').read_text())
    assert set(data['protected_paths'])=={staged.name,other.name}
    run(runner.attach('t1',item['run_id'],'thread'))
    if change=='committed':
        sha=commit(repo)
    else:
        (repo/'feature.txt').write_text('本次提交')
        subprocess.run(['git','-C',str(repo),'-c','user.name=测试','-c','user.email=test@example.local',
                        'commit','--only','-m','实现任务','--','feature.txt'],capture_output=True,check=True)
        sha=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    if change=='overwritten':
        other.write_text('改动')
    if change=='index-changed':
        staged.write_text('其他暂存')
        subprocess.run(['git','-C',str(repo),'add','--',staged.name],check=True)
        staged.write_text('未暂存')
    if change=='new-work':
        (repo/'unexpected').touch()
    outcome(root,sha)
    result=run(runner.scan())
    if change=='untouched':
        assert result['submitted'] and not result['issues'],result
        assert staged.read_text()=='未暂存' and other.read_text()=='保留'
        assert subprocess.check_output(['git','-C',str(repo),'show',':'+staged.name]).decode()=='待提交'
    else:
        assert result['issues'][0]['code']=='PROTECTED_CHANGES_MODIFIED'
        assert not any(n=='submit_result' for n,_ in p.calls)


def test_completed_upload_timeout_uses_one_put_and_the_same_receipt_after_restart(handoff):
    runner,p,repo,_,root=handoff
    original=p.call
    uploads=[]
    receipts=[]

    async def call_tool(name,args):
        if name=='prepare_upload':
            return {'upload_id':'up','upload_url':'/upload','expires_at':'2099-01-01T00:00:00+00:00'}
        if name=='complete_upload':
            receipts.append(args['request_id'])
            if len(receipts)==1:
                raise TimeoutError()
            return {'file_id':'out','ready':True}
        return await original(name,args)

    async def put(path,content):
        uploads.append((path,content))

    p.call=call_tool
    p.put=put
    output=root/'evidence.txt'
    output.write_text('验证已完成')
    outcome(root,commit(repo),artifact_paths=[str(output.relative_to(repo))],links=['https://example.test/report'])
    assert run(runner.supervise())['issues']
    restarted=Runner(runner.config,p,now=runner.now)
    assert not run(restarted.supervise())['issues']
    assert len(uploads)==1 and len(receipts)==2 and receipts[0]==receipts[1]
    sent,=[args for name,args in p.calls if name=='submit_result']
    assert sent['file_ids']==['out'] and sent['links']==[{'url':'https://example.test/report'}]


@pytest.mark.parametrize('override',[{'user_id':'another'},{'credential_id':'replacement'}])
@pytest.mark.asyncio
async def test_identical_account_label_cannot_select_another_subscription(override):
    from task_center.agent_runner.client import connect,PlatformError

    class Client:
        async def get(self,*args,**kwargs):
            class Response:
                status_code=200
                def json(self):
                    return dict({'account_name':'成员','user_id':'a','credential_id':'sub'},**override)
            return Response()
    with pytest.raises(PlatformError,match='ACCOUNT_KEY_MISMATCH'):
        async with connect('https://example.test/mcp','test',http_client=Client(),
                           account_name='成员',user_id='a',credential_id='sub'):
            pytest.fail('账号或订阅凭证变化时不应启动会话')


@pytest.mark.parametrize('bound',[False,True])
def test_busy_original_thread_can_fall_back_only_before_binding(handoff,bound):
    from task_center.agent_runner.runner import RunnerError
    runner,p,repo,_,root=handoff
    outcome(root,commit(repo))
    assert run(runner.scan())['submitted']
    p.task.update(status='in_progress',execution_lease=None,returned_for_changes=True,
                  latest_delivery={'id':'d1','version':2,'reviews':[dict(result='reject',reason='补充校验')]})
    item,=run(runner.scan(allow_rework=True))['dispatches']
    assert item['action']=='resume' and item['thread_id']=='thread'
    args=('t1',item['run_id'],'thread')
    if bound:
        run(runner.attach(*args))
    else:
        fresh=run(runner.fresh_rework(*args))
        assert fresh['action']=='create' and fresh['target']==item['target']
        assert 'thread_id' not in fresh and '补充校验' in fresh['prompt']
        assert fresh['run_id']==item['run_id']
    with pytest.raises(RunnerError,match='REWORK_FALLBACK_UNAVAILABLE'):
        run(runner.fresh_rework(*args))
    if not bound:
        run(runner.attach('t1',item['run_id'],'new-thread'))
    assert not run(runner.scan())['dispatches']
    assert len([n for n,_ in p.calls if n=='claim_task'])==2


@pytest.mark.parametrize('modified',[False,True])
def test_ticket_in_real_repo_can_submit_with_or_without_code_changes(setup_runner,modified):
    runner,p,repo,_=setup_runner
    runner.config.update(worker_handoff=True)
    p.task.update(type='ticket',execution_context={'local_directory':str(repo),'customer_id':'customer'})
    commit(repo,'基线')
    item,=run(runner.scan())['dispatches']
    job=runner.state['jobs']['t1']
    assert not job.get('execution_profile')
    run(runner.attach('t1',item['run_id'],'thread'))
    outcome(runner.handoff_root(job),commit(repo) if modified else '')
    assert run(runner.scan())['submitted']
    sent,=[args for name,args in p.calls if name=='submit_result']
    assert ('本地提交' in sent['summary'])==modified
