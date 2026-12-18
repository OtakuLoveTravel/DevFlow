"""Interactive execution uses a real pairing, browser, CSRF, SQLite transaction and MCP dispatch."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from task_center import devices, workbench
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.api import rotate_credential
from task_center.entrypoints.mcp.models import TaskLease
from task_center.entrypoints.mcp.service import dispatch, update_credential_scopes
from task_center.models import AuditEvent
from task_center.services import TaskService
from test_mcp import mcp_db, published_task
from test_devices import call, register
from test_plugin_pairing import client, start, poll, login, APPROVAL
from test_plugin_workbench import board, intent, BASE, key


@pytest.fixture
def paired(client):
    client.app.include_router(workbench.router)
    client.app.include_router(devices.router)
    headers = login(client)
    path, data, _ = start(client)
    assert client.post(path+'/approve',headers=headers,json=dict(APPROVAL,can_work=True)).status_code == 200
    return poll(client,data)['token'], headers


def here(token,task):
    return BASE+'/intents/'+intent(token,task,'start_here')['id']+'/confirm'


def get_task(token,task):
    return dispatch(token,'get_task',dict(task_id=task['id']))['data']


def test_review_outputs_is_private_read_only_and_bound_to_the_lease(client, paired, mcp_db, monkeypatch, tmp_path):
    from task_center.core import database
    from task_center.models import File
    root = tmp_path/'review'
    (root/'files').mkdir(parents=True)
    monkeypatch.setattr(database, 'DATA_DIR', root)
    token, headers = paired
    task = published_task(mcp_db, title='核对导出页面')
    other = published_task(mcp_db, title='另一个任务')
    assert client.post(here(token,task),headers=headers,json={}).status_code==200
    detail = get_task(token,task)
    assert 'UI' in {c['id'] for c in detail['quality_checklist']}
    with mcp_db['factory']() as db:
        for ident, owner in [('visible',task),('foreign',other)]:
            (root/'files'/ident).write_text('敏感数字 87654\n[待填写]',encoding='utf-8')
            db.add(File(id=ident,storage_key=ident,task_id=owner['id'],created_by='alice',
                        kind='output',filename='内部文件.txt',ready=True))
        db.commit()
    args = dict(task_id=task['id'],lease_id=detail['execution_lease']['lease_id'],
                expected_version=detail['version'],summary='希望以上对你有所帮助',file_ids=['visible'])
    for principal, patch, code in [(mcp_db['token'],{},'FORBIDDEN'),(token,{'lease_id':'other'},'LEASE_CONFLICT'),
                                    (token,{'expected_version':999},'VERSION_CONFLICT'),
                                    (token,{'file_ids':['foreign']},'NOT_FOUND')]:
        with pytest.raises(AppError) as exc:
            dispatch(principal,'review_delivery',{**args,**patch})
        assert exc.value.code==code
    review = dispatch(token,'review_delivery',args)['data']
    warnings = review['quality_warnings']
    assert len(warnings)==2 and '第2行' in warnings[1]
    assert all(term not in str(review) for term in ('敏感数字','87654','内部文件','[待填写]'))
    assert get_task(token,task)['version']==detail['version']
    assert (root/'files'/'visible').read_text(encoding='utf-8')=='敏感数字 87654\n[待填写]'
    result=call(token,'submit_result',**args,quality_warnings=warnings)
    assert any(item.startswith('送验前提示') for item in result['delivery_review_hints'])
    with pytest.raises(AppError):
        dispatch(token,'review_delivery',args)


def test_confirm_claim_once_and_submit(client,paired,mcp_db):
    token, headers = paired
    task = published_task(mcp_db)
    assert 'start_here' in board(token)['items'][0]['allowed_actions']
    assert 'claim_task' not in get_task(token,task)['allowed_actions']
    with pytest.raises(AppError):
        call(token,'claim_task',task_id=task['id'],expected_version=task['version'])
    url = here(token,task)
    assert client.post(url,json={}).status_code == 403
    assert client.post(url,headers=headers,json={'lease_seconds':1800}).status_code == 422
    assert not get_task(token,task)['execution_lease']
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _:client.post(url,headers=headers,json={}),range(2)))
    assert sorted(r.status_code for r in replies)==[200,410]
    assert 'lease_id' not in str([r.json() for r in replies])
    detail = get_task(token,task)
    lease = detail['execution_lease']
    assert lease['owned_by_me'] and detail['status']=='in_progress'
    assert 880 < (datetime.fromisoformat(lease['expires_at']) - datetime.now(timezone.utc)).total_seconds() <= 900
    item, = board(token)['items']
    assert 'lease_id' not in str(item) and item['lease_expires_at']==lease['expires_at']
    assert {'update_progress','renew_claim','release_claim','submit_result'} <= set(item['allowed_actions'])
    assert 'start_here' not in item['allowed_actions']
    assert 'lease_id' not in get_task(mcp_db['token'],task)['execution_lease']
    change = dict(task_id=task['id'],lease_id=lease['lease_id'])
    with pytest.raises(AppError):
        call(mcp_db['token'],'update_progress',**change,expected_version=detail['version'],progress=90)
    with pytest.raises(AppError):
        call(token,'renew_claim',**change,lease_version=1,lease_seconds=1800)
    assert call(token,'renew_claim',**change,lease_version=1)['lease_version']==2
    progress = call(token,'update_progress',**change,expected_version=detail['version'],progress=60,blocked_reason='待复验')
    assert board(token)['items'][0]['phase']=='blocked'
    result = call(token,'submit_result',**change,expected_version=progress['version'],summary='复验完成',test_evidence='通过两次重试')
    assert result['status']=='pending_review'
    assert not get_task(token,task)['execution_lease']
    with mcp_db['factory']() as db:
        action=db.scalar(select(AuditEvent).where(AuditEvent.action=='agent.workbench.start_here'))
        assert action.actor_id=='alice' and action.details['task_id']==task['id']


def test_interactive_device_cannot_become_unattended(client,paired,mcp_db):
    token, headers = paired
    task = published_task(mcp_db)
    with pytest.raises(AppError):
        register(token)
    device = register(token,capabilities=['workbench'],enabled=False)
    assert device['can_work'] and not device['enabled']
    device_url = '/api/v1/devices/'+device['id']+'/'
    assert client.post(device_url+'automatic',headers=headers).status_code==409
    with mcp_db['factory']() as db:
        with pytest.raises(AppError):
            rotate_credential(device['credential_id'],{},db,mcp_db['admin'])
        with pytest.raises(AppError) as exc:
            update_credential_scopes(db,mcp_db['admin'],device['credential_id'],{})
        assert exc.value.code=='FORBIDDEN'
    assert client.post(here(token,task),headers=headers,json={}).status_code==200
    detail = get_task(token,task)
    change=dict(task_id=task['id'],lease_id=detail['execution_lease']['lease_id'],expected_version=detail['version'])
    for action in ('pause','resume','disconnect'):
        assert client.post(device_url+action,headers=headers).status_code==200
        with pytest.raises(AppError):
            call(token,'update_progress',**change,progress=10)
    with pytest.raises(AppError):
        board(token)


def test_reservation_and_competing_lease(client,paired,mcp_db):
    token, headers = paired
    task = published_task(mcp_db)
    url = here(token,task)
    device = register(mcp_db['token'])
    args=dict(task_id=task['id'],expected_version=task['version'])
    with mcp_db['factory']() as db:
        request=devices.request_run(task['id'],dict(request_id='run',device_id=device['id'],
                                   expected_version=task['version']),db,mcp_db['alice'])
    assert 'start_here' not in board(token)['items'][0]['allowed_actions']
    assert client.post(url,headers=headers,json={}).json()['code']=='RUN_RESERVED'
    claim = call(mcp_db['token'],'claim_task',**args,device_key='a'*32,run_request_id=request['id'])
    assert client.post(url,headers=headers,json={}).status_code==409
    row,=board(token)['items']
    assert not set(row['allowed_actions']).intersection({'start_here','renew_claim','submit_result'})
    with mcp_db['factory']() as db:
        assert db.get(TaskLease,claim['lease_id']).active


def test_start_requires_both_opt_ins_and_live_approval(client,paired,mcp_db):
    token, headers = paired
    task=published_task(mcp_db,human_confirm=False)
    assert 'start_here' not in board(token)['items'][0]['allowed_actions']
    with pytest.raises(AppError):
        here(token,task)
    with mcp_db['factory']() as db:
        task=TaskService(db,mcp_db['alice']).action(task['id'],'set_ai_execution',
            dict(expected_version=task['version'],ai_execution_confirmed=True,ai_instructions='复核后送验'))
    with pytest.raises(AppError):
        here(key(mcp_db),task)
    url=here(token,task)
    with mcp_db['factory']() as db:
        TaskService(db,mcp_db['alice']).action(task['id'],'set_ai_execution',
            dict(expected_version=task['version'],ai_execution_confirmed=False))
    assert client.post(url,headers=headers,json={}).status_code==409


def test_release_requires_fresh_confirmation_and_revocation_ends_write(client,paired,mcp_db):
    token, headers = paired
    task=published_task(mcp_db)
    url=here(token,task)
    assert client.post(url,headers=headers,json={}).status_code==200
    detail=get_task(token,task)
    lease=detail['execution_lease']
    assert not call(token,'release_claim',task_id=task['id'],lease_id=lease['lease_id'],
                    lease_version=lease['lease_version'])['active']
    assert client.post(url,headers=headers,json={}).status_code==410
    assert 'start_here' in board(token)['items'][0]['allowed_actions']
    new=intent(token,detail,'start_here',request_id='restart')
    assert client.post(BASE+'/intents/'+new['id']+'/confirm',headers=headers,json={}).status_code==200
    current=get_task(token,task)
    new_lease=current['execution_lease']['lease_id']
    assert new_lease != lease['lease_id']
    with mcp_db['factory']() as db:
        TaskService(db,mcp_db['alice']).action(task['id'],'set_ai_execution',
            dict(expected_version=current['version'],ai_execution_confirmed=False))
        assert not db.get(TaskLease,new_lease).active
    with pytest.raises(AppError):
        call(token,'update_progress',task_id=task['id'],lease_id=new_lease,expected_version=current['version'],progress=50)


@pytest.mark.asyncio
async def test_interactive_tool_discovery(paired):
    import httpx2
    from fastapi import FastAPI
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from task_center.entrypoints.mcp.server import create_mcp_app
    token,_ = paired
    mcp_app = create_mcp_app()
    app = FastAPI()
    app.mount('/mcp', mcp_app)
    async with mcp_app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
                                      headers={'Authorization':f'Bearer {token}'},follow_redirects=True) as http:
            async with streamable_http_client('http://testserver/mcp/',http_client=http) as streams:
                async with ClientSession(*streams) as session:
                    await session.discover()
                    tools = {t.name:t for t in (await session.list_tools()).tools}
                    assert tools['get_workbench'].meta['devflow/workbenchMode']=='interactive'
                    assert {'prepare_upload','complete_upload','submit_result','renew_claim','release_claim',
                            'update_progress','create_task_intent'} <= tools.keys()
                    assert not {'claim_task','update_task','report_preflight','change_task_status','request_run',
                                'cancel_run','create_task','complete_task'}.intersection(tools)


def test_interactive_relay_requires_matching_snapshot_and_one_confirmation(client, paired, mcp_db):
    from test_handoff import evidence
    token, headers = paired
    task = published_task(mcp_db)
    assert client.post(here(token,task),headers=headers,json={}).status_code == 200
    detail = get_task(token,task)
    args = dict(task_id=task['id'], expected_version=detail['version'])
    old = dict(**args, lease_id=detail['execution_lease']['lease_id'])
    frozen = call(token, 'save_handoff', **old, evidence=evidence())
    assert not set(board(token)['items'][0]['allowed_actions']).intersection(
        {'renew_claim','submit_result','release_claim','update_progress','start_here','resume_here'})
    proof = dict(handoff_id=frozen['handoff_id'], commit=evidence()['commit'],
                 clean=True, workspace_project_id='p1')
    def request(**overrides):
        return call(token,'create_task_intent',**args,action='resume_here',handoff={**proof,**overrides})
    with pytest.raises(AppError):
        request()
    call(token,'confirm_handoff_stop',**old, handoff_id=proof['handoff_id'], commit=proof['commit'],
         pushed=True, stopped=True, clean=True)
    assert 'resume_here' in board(token)['items'][0]['allowed_actions']
    for invalid in [dict(commit='b'*40),dict(clean=False),dict(workspace_project_id='p2'),dict(handoff_id='wrong')]:
        with pytest.raises(AppError):
            request(**invalid)
    with pytest.raises(AppError):
        call(token,'receive_handoff',**args,**proof)
    with pytest.raises(AppError):
        here(token,detail)
    ticket = request()
    url = BASE+'/intents/'+ticket['id']
    assert client.get(url).json()['handoff']['commit']==proof['commit']
    assert client.post(url+'/confirm',json={}).status_code==403
    assert not get_task(token,task)['execution_lease']
    other = BASE+'/intents/'+request()['id']
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda u:client.post(u+'/confirm',headers=headers,json={}), [url,other]))
    assert sorted(r.status_code for r in replies)==[200,409]
    used = url if replies[0].status_code==200 else other
    assert client.post(used+'/confirm',headers=headers,json={}).status_code==410
    with pytest.raises(AppError):
        call(token,'submit_result',**old,summary='旧会话不可提交')
    new = get_task(token,task)['execution_lease']
    assert new['owned_by_me'] and new['lease_id']!=old['lease_id']
    from task_center.team_flow import build_team_flow
    with mcp_db['factory']() as db:
        flow = build_team_flow(db, mcp_db['alice'], 'p1')
        steps = next(n['steps'] for n in flow['nodes'] if n['id'] == task['id'])
        relay = [step for step in steps if 'handoff' in step['action']]
        assert [step['action'] for step in relay] == ['save_handoff','confirm_handoff_stop','receive_handoff']
        assert all(step['after']['status'] == 'in_progress' for step in relay)
        assert proof['commit'] not in str(relay) and new['lease_id'] not in str(relay)


def test_codex_delegated_decisions(client, mcp_db, paired):
    old, headers = paired
    task = published_task(mcp_db, human_confirm=False, acceptor_id='alice')
    args = dict(task_id=task['id'], expected_version=task['version'], action='authorize', request_id='confirm-ai')
    tool = 'apply_task_decision'
    with pytest.raises(AppError) as denied:
        dispatch(old, tool, args)
    assert denied.value.code == 'FORBIDDEN'
    path, data, _ = start(client)
    approval = dict(APPROVAL, can_decide=True)
    other, _, _ = start(client, 'claude')
    assert client.post(other+'/approve', headers=headers, json=dict(approval,can_work=True)).status_code == 403
    assert client.post(path+'/approve', headers=headers, json=approval).status_code == 422
    assert client.post(path+'/approve', headers=headers, json=dict(approval,can_work=True)).status_code == 200
    token = poll(client, data)['token']
    with pytest.raises(AppError) as unsupported:
        dispatch(token, tool, dict(args,action='publish'))
    assert unsupported.value.code == 'VALIDATION_ERROR'
    result = dispatch(token, tool, args)
    assert result['data']['ai_execution_confirmed'] and dispatch(token, tool, args) == result
    with pytest.raises(AppError) as stale:
        dispatch(token, tool, dict(args,request_id='stale'))
    assert stale.value.code == 'VERSION_CONFLICT'
    with mcp_db['factory']() as db:
        service = TaskService(db, mcp_db['alice'])
        row = service.get_task(task['id'])
        assert row['ai_instructions'] and not db.scalar(select(TaskLease))
        started = service.action(task['id'],'start',dict(expected_version=row['version']))
        service.action(task['id'],'submit',dict(expected_version=started['version'],summary='交付',test_evidence='测试通过'))
    row, = board(token,view='review')['items']
    review = dict(task_id=row['id'], expected_version=row['version'], action='accept', request_id='review')
    with pytest.raises(AppError) as changed:
        dispatch(token,tool,dict(review,delivery_id='old'))
    assert changed.value.code == 'VERSION_CONFLICT'
    review['delivery_id'] = row['delivery_id']
    accepted = dispatch(token, tool, review)
    assert accepted['data']['status'] == 'accepted'
    assert dispatch(token,tool,review) == accepted
    assert not board(token,view='review')['items']

    from task_center.models import ProjectMember
    with mcp_db['factory']() as db:
        audits = db.scalars(select(AuditEvent).where(AuditEvent.action.like('agent.workbench.direct.%'))).all()
        assert {a.action for a in audits} == {'agent.workbench.direct.authorize', 'agent.workbench.direct.accept'}
        assert len(audits) == 2
        db.query(ProjectMember).filter_by(user_id='alice', project_id='p1').delete()
        db.commit()
    with pytest.raises(AppError) as revoked:
        dispatch(token, tool, review)
    assert revoked.value.code == 'FORBIDDEN'


def test_codex_author_opt_in(client, mcp_db, paired):
    from test_mcp import new_draft
    from task_center.entrypoints.mcp.service import authenticate, tool_visible
    old, headers = paired
    task = new_draft(mcp_db, human_confirm=False, assignee_id='alice')
    args = dict(task_id=task['id'], expected_version=task['version'], request_id='publish')
    for tool in ('publish_task','edit_task'):
        with pytest.raises(AppError) as denied:
            dispatch(old, tool, {**args, **({'patch':{'title':'修改标题'}} if tool=='edit_task' else {})})
        assert denied.value.code == 'FORBIDDEN'
    path, data, _ = start(client)
    approval = dict(APPROVAL, can_author=True, can_work=True)
    other, _, _ = start(client, 'claude')
    assert client.post(other+'/approve', headers=headers, json=approval).status_code == 403
    assert client.post(path+'/approve', headers=headers, json=dict(approval,can_work=False)).status_code == 422
    assert client.post(path+'/approve', headers=headers, json=approval).status_code == 200
    token = poll(client, data)['token']
    with mcp_db['factory']() as db:
        key, _ = authenticate(db, token)
        assert 'tasks:manage' not in key.scopes
        assert all(tool_visible(t,key) for t in ('publish_task','edit_task'))
        assert not any(tool_visible(t,key) for t in ('start_task','complete_task','list_tasks','apply_task_decision'))
    assert {'edit_task','publish_task'} <= set(get_task(token,task)['allowed_actions'])
    result = dispatch(token,'publish_task',args)
    assert result['data']['status']=='todo' and not result['data']['ai_execution_confirmed']
    assert dispatch(token,'publish_task',args)==result
    edit=dict(args,request_id='edit',patch={'title':'修改后的标题'})
    with pytest.raises(AppError) as stale:
        dispatch(token,'edit_task',edit)
    assert stale.value.code=='VERSION_CONFLICT'
    edit['expected_version']=result['data']['version']
    edited=dispatch(token,'edit_task',edit)
    assert edited['data']['title']=='修改后的标题'
    assert dispatch(token,'edit_task',edit)==edited
    with pytest.raises(AppError) as denied:
        dispatch(token,'start_task',dict(args,request_id='start',expected_version=edited['data']['version']))
    assert denied.value.code=='FORBIDDEN'


def test_enable_author_on_existing_codex_keeps_other_scopes(paired,mcp_db):
    from task_center.entrypoints.mcp.service import authenticate, enable_codex_author, tool_visible
    token, _ = paired
    with mcp_db['factory']() as db:
        key, actor = authenticate(db,token)
        previous = set(key.scopes)
        with pytest.raises(AppError):
            enable_codex_author(db,actor,key.id,previous)
        with pytest.raises(AppError):
            enable_codex_author(db,mcp_db['admin'],key.id,previous)
        enable_codex_author(db,mcp_db['alice'],key.id,previous)
        key, _ = authenticate(db,token)
        assert set(key.scopes)==previous | {'workbench:author'}
        assert tool_visible('publish_task',key) and tool_visible('edit_task',key)
