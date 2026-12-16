"""一次本人授权，两个独立 Codex 会话。沿用真实配对、CSRF、服务层及 SQLite 租约。"""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select

from task_center import devices
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import now
from task_center.entrypoints.mcp.service import dispatch
from task_center.services import TaskService
from test_devices import call, action
from test_handoff import evidence
from test_interactive_workbench import paired, get_task
from test_mcp import mcp_db, published_task
from test_plugin_pairing import client
from test_plugin_workbench import BASE


@pytest.fixture
def chain(client, paired, mcp_db, request):
    token, headers = paired
    device = call(token, 'device_heartbeat', client='codex', name='DevFlow · codex',
                  version='2.1.0', enabled=False, capabilities=['workbench'])
    confirmed = getattr(request, 'param', True)
    task = published_task(mcp_db,human_confirm=confirmed)
    proof = dict(workspace_project_id='p1', branch='main', commit='a'*40, clean=True, session_id=str(uuid4()))
    ticket = call(token, 'create_task_intent', action='authorize_relay', task_id=task['id'],
                  expected_version=task['version'], workspace=proof)
    path = BASE + '/intents/' + ticket['id']
    def approve():
        decision = dict(max_handoffs=1, duration_minutes=30)
        if not confirmed:
            decision['ai_instructions']='限本任务只读核对和回归'
        reply = client.post(path+'/confirm', headers=headers, json=decision)
        assert reply.status_code == 200, reply.text
        return reply.json()
    def status():
        return dispatch(token, 'get_codex_relay', dict(task_id=task['id'], relay_id=ticket['relay_id']))['data']
    def claim(**override):
        return call(token, 'claim_codex_relay', **dict(dict(task_id=task['id'], relay_id=ticket['relay_id'],
                    expected_version=status()['version'], workspace=proof), **override))
    return token, headers, device, task, proof, path, approve, status, claim


def test_desktop_prompt_only_for_a_matching_pairing(client, chain, mcp_db):
    from task_center.entrypoints.mcp.models import AgentCredential
    token, headers, device, task, proof, path, _, _, _ = chain

    def available():
        page = client.get(BASE, params={'view':'execute'}).json()
        return next(r['codex_prompt_available'] for r in page['items'] if r['id'] == task['id'])

    assert available()
    assert 'codex_prompt_available' not in dispatch(token, 'get_workbench', {'view':'execute'})['data']['items'][0]
    action(mcp_db, device, 'pause')
    assert not available()
    action(mcp_db, device, 'resume')
    assert available()
    with mcp_db['factory']() as db:
        key = db.scalar(select(AgentCredential).where(AgentCredential.name == 'DevFlow · codex'))
        key.project_ids = ['p2']
        db.commit()
        assert not available()
        key.project_ids = ['p1']
        key.task_types = ['unrelated']
        db.commit()
        assert not available()
        key.task_types = []
        db.commit()
    assert available()
    # 暂停即撤销原票据，恢复设备后必须新建授权请求。
    decision = dict(max_handoffs=1, duration_minutes=30)
    assert client.post(path+'/confirm', headers=headers, json=decision).status_code == 409
    ticket = call(token, 'create_task_intent', action='authorize_relay', task_id=task['id'],
                  expected_version=task['version'], workspace=proof)
    assert client.post(BASE+'/intents/'+ticket['id']+'/confirm', headers=headers, json=decision).status_code == 200
    assert not available()


@pytest.mark.parametrize('chain',[False],indirect=True)
def test_prompt_offline_and_task_blockers(client, chain, mcp_db):
    from task_center.models import Task, TaskDependency, Project
    from task_center.entrypoints.mcp.models import AgentCredential
    _, _, device, task, *_ = chain
    other = published_task(mcp_db,title='接力前置任务')

    def available():
        items = client.get(BASE, params={'view':'execute'}).json()['items']
        return next(r['codex_prompt_available'] for r in items if r['id']==task['id'])

    with mcp_db['factory']() as db:
        dev = db.get(devices.Device,device['id'])
        dev.last_seen_at = devices.timestamp(-3600)
        key = db.get(AgentCredential,dev.credential_id)
        db.commit()
        assert available()
        key.expires_at = devices.timestamp(-1)
        db.commit()
        assert not available()
        key.expires_at = devices.timestamp(600)
        row = db.get(Task,task['id'])
        row.blocked_reason = '等待确认'
        db.commit()
        assert not available()
        row.blocked_reason = ''
        project = db.get(Project,'p1')
        project.status = 'paused'
        db.commit()
        assert not available()
        project.status = 'active'
        db.commit()
        assert available()
        db.add(TaskDependency(task_id=task['id'],depends_on_id=other['id']))
        db.commit()
        assert not available()


def checkpoint(token, status, claim):
    running = claim()
    state = dispatch(token, 'get_execution_status', {'task_id':running['task_id']})['data']
    assert state['device']['mode'] == 'interactive'
    args = dict(task_id=running['task_id'], lease_id=running['lease_id'], expected_version=running['version'])
    from task_center.handoff import attempt
    from task_center.execution_status import session_aliases
    from task_center.entrypoints.mcp.models import TaskLease
    ident = attempt(TaskLease(id=running['lease_id']))
    call(token, 'report_step_event', **args, run_id=args['task_id'], attempt_id=ident,
         session_alias=session_aliases(ident)[0], step_id='baseline', kind='stopped',
         occurred_at=now(), summary='基线已核对并停机')
    saved = call(token, 'save_handoff', **args, evidence=evidence())
    assert status()['state'] == 'frozen'
    receipt = dict(args, handoff_id=saved['handoff_id'])
    call(token, 'confirm_handoff_stop', **receipt, clean=True, stopped=True, pushed=True, commit='a'*40)
    assert status()['state'] == 'ready'
    return dict(receipt, relay_id=status()['relay_id'])


@pytest.mark.parametrize('chain',[True,False],indirect=True)
def test_once_then_no_browser_until_review(client, chain, mcp_db):
    token, headers, _, task, proof, path, approve, status, claim = chain
    assert status()['state'] == 'pending'
    with pytest.raises(AppError):
        claim()
    assert client.get(path).json()['relay']['branch'] == 'main'
    assert client.post(path+'/confirm', json={'max_handoffs':1,'duration_minutes':30}).status_code == 403
    for decision in [{},dict(max_handoffs=0,duration_minutes=30),dict(max_handoffs=2,duration_minutes=999)]:
        assert client.post(path+'/confirm', headers=headers, json=decision).status_code in (400,422)
    approve()
    assert client.post(path+'/confirm', headers=headers, json={}).status_code == 410
    assert status()['state'] == 'authorized'
    assert get_task(token, task)['execution_lease'] is None
    with pytest.raises(AppError):
        claim(workspace=dict(proof, session_id=str(uuid4())))
    receipt = checkpoint(token, status, claim)
    b = dict(proof,session_id=str(uuid4()))
    take = dict(workspace=b, handoff_id=receipt['handoff_id'])
    with pytest.raises(AppError):
        claim(**take)
    def launch(_):
        try:
            return call(token,'reserve_codex_successor', **receipt)['launch']
        except AppError:
            return False
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(launch, range(2))) == [False,True]
    assert status()['state'] == 'launching'
    active_page = dispatch(token, 'get_workbench', {'view':'execute'})['data']
    current = next(r for r in active_page['items'] if r['id']==task['id'])
    assert current['phase'] == 'claimed' and current['relay']['state'] == 'launching'
    assert not current['allowed_actions'] and not current['gaps']
    for bad in [proof,dict(b,commit='b'*40),dict(b,branch='wrong'),dict(b,clean=False),dict(b,workspace_project_id='p2')]:
        with pytest.raises(AppError):
            claim(**dict(take,workspace=bad))
    def compete(_):
        try:
            return claim(**dict(take,workspace=dict(b,session_id=str(uuid4()))))
        except AppError:
            return None
    with ThreadPoolExecutor(2) as pool:
        winner, = [r for r in pool.map(compete, range(2)) if r]
    assert status()['remaining_handoffs'] == 0
    assert 'lease_id' not in get_task(token, task)['execution_lease']
    assert winner['lease_id'] != receipt['lease_id']
    assert status()['execution_phase']=='claimed'  # previous stopped event belongs to another attempt
    args = dict(task_id=task['id'], expected_version=winner['version'], lease_id=winner['lease_id'])
    with pytest.raises(AppError):
        call(token,'save_handoff',**args,evidence=evidence())
    with pytest.raises(AppError):
        call(token,'submit_result',**dict(args,lease_id=receipt['lease_id']),summary='过期')
    result = call(token,'submit_result',**args,summary='回归通过',test_evidence='两项通过')
    assert result['status']=='pending_review' and status()['state']=='submitted'
    assert 'lease_id' not in str(status())
    assert status()['task_status']=='pending_review' and status()['handoffs_completed']==1
    page = dispatch(token, 'get_workbench', {'view':'execute'})['data']
    ticket, = page['relay_receipts']
    assert ticket['number']==task['number'] and ticket['state']=='submitted'
    assert ticket['task_status']=='pending_review' and ticket['handoffs_completed']==1
    assert ticket['session_count']==2 and ticket['latest_delivery_version']==1
    assert not {'lease_id','relay_id','branch','commit','sessions','summary','test_evidence'} & ticket.keys()
    assert not dispatch(token, 'get_workbench', {'view':'execute','q':'没有这个任务'})['data']['relay_receipts']
    for view in ['execute','created']:
        items=dispatch(token, 'get_workbench', {'view':view})['data']['items']
        assert all('authorize' not in r['allowed_actions'] for r in items if r['id']==task['id'])
    if not page['items'][0]['confirmed']:
        with pytest.raises(AppError):
            get_task(token, task)
    with mcp_db['factory']() as db:
        service=TaskService(db,mcp_db['admin'])
        review=service.action(task['id'],'accept',dict(expected_version=result['version'],
            delivery_id=result['delivery_id']))
        assert review['status']=='accepted'
    after = dispatch(token, 'get_workbench', {'view':'execute'})['data']
    assert after['relay_receipts'][0]['task_status']=='accepted'
    assert not any(r['id']==task['id'] for r in after['items'])
    with pytest.raises(AppError):
        claim(**take)


@pytest.mark.parametrize('stage',['pending','authorized','ready','launching'])
def test_device_pause_is_final_for_existing_relay(client, chain, mcp_db, stage):
    token, headers, device, task, proof, path, approve, status, claim = chain
    if stage!='pending':
        approve()
    if stage in ('ready','launching'):
        receipt=checkpoint(token,status,claim)
        if stage=='launching':
            launch={**receipt,'request_id':'single-reservation'}
            assert call(token,'reserve_codex_successor',**launch)['launch'] is True
            assert call(token,'reserve_codex_successor',**launch)['launch'] is False
    assert status()['state']==stage
    action(mcp_db,device,'pause')
    action(mcp_db,device,'resume')
    assert status()['state']=='revoked'
    if stage=='pending':
        assert client.post(path+'/confirm',headers=headers,json={'duration_minutes':10,'max_handoffs':1}).status_code==409
    with pytest.raises(AppError):
        claim()


@pytest.mark.parametrize('stop',['web','device','stale','expire','lease'])
def test_combined_authorization_not_inherited(client, paired, mcp_db, stop):
    from task_center.automation import router as automation_router
    client.app.include_router(automation_router)
    from task_center.workbench_models import CodexRelay
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.models import Task
    token,headers = paired
    device = call(token,'device_heartbeat',client='codex',name='DevFlow · codex',version='2.1.0',
                  capabilities=['workbench'],enabled=False)
    task = published_task(mcp_db, human_confirm=False)
    proof = dict(workspace_project_id='p1',branch='main',commit='a'*40,clean=True,session_id=str(uuid4()))
    intent = call(token,'create_task_intent',action='authorize_relay',task_id=task['id'],
                  expected_version=task['version'],workspace=proof)
    path = BASE+'/intents/'+intent['id']
    assert client.get(path).json()['relay']['needs_instructions']
    reply = client.post(path+'/confirm',headers=headers,json=dict(max_handoffs=1,duration_minutes=5,
        ai_instructions='只在干净工作区执行回归'))
    assert reply.status_code == 200,reply.text
    info = reply.json()
    assert info['version']==task['version']+1
    with pytest.raises(AppError):
        get_task(mcp_db['token'], task)
    req = dict(relay_id=info['relay_id'],task_id=task['id'],expected_version=info['version'],
               workspace=proof,request_id='stable')
    result = call(token,'claim_codex_relay',**req)
    assert call(token,'claim_codex_relay',**req)==result
    assert result['expires_at']<=info['expires_at']
    page = client.get(BASE,params={'view':'execute'}).json()
    entry = next(item for item in page['items'] if item['id']==task['id'])
    assert entry['phase']==entry['relay']['execution_phase']=='claimed'
    assert page['counts']['claimed']==1 and not page['counts'].get('running')
    assert client.get(BASE+'/relays').json()[0]['execution_phase']=='claimed'
    assert client.get('/api/v1/automation').json()['tasks'][0]['phase']=='claimed'
    args = dict(task_id=task['id'],lease_id=result['lease_id'])
    progress = call(token,'update_progress',**args,expected_version=result['version'],progress=20)
    assert get_task(token,task)['version']==progress['version']
    assert call(token,'renew_claim',**args,lease_version=1)['expires_at']<=info['expires_at']
    current = client.get(BASE+'/relays').json()[0]
    assert current['state']==current['execution_phase']=='running'
    assert client.get('/api/v1/automation').json()['tasks'][0]['phase']=='running'
    assert current['signal_valid_until'] and current['lease_expires_at']
    page = client.get(BASE,params={'view':'execute'}).json()
    assert page['counts']['running']==1 and not page['counts'].get('claimed')
    if stop=='web':
        revoke=BASE+'/relays/'+info['relay_id']+'/revoke'
        assert client.post(revoke,json={}).status_code==403
        assert client.post(revoke,headers=headers,json={}).json()['state']=='revoked'
    elif stop=='device':
        action(mcp_db,device,'pause')
        action(mcp_db,device,'resume')
    else:
        with mcp_db['factory']() as db:
            if stop=='expire':
                db.get(CodexRelay,info['relay_id']).expires_at=devices.timestamp(-1)
            elif stop=='lease':
                db.get(TaskLease,args['lease_id']).expires_at=devices.timestamp(-1)
            else:
                db.get(Task,task['id']).version+=1
            db.commit()
    assert client.get(BASE+'/relays').json()[0]['state'] in ('revoked','stale','expired')
    with mcp_db['factory']() as db:
        from task_center.codex_relay import active
        assert not active(db,db.get(Task,task['id']))
        assert not TaskService(db,mcp_db['alice']).get_task(task['id'])['ai_execution_confirmed']
    with pytest.raises(AppError):
        call(token,'renew_claim',**args,lease_version=2)
    with pytest.raises(AppError):
        call(token,'claim_codex_relay',**req)
