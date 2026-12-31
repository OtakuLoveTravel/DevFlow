"""Codex direct delegation through real pairing, MCP dispatch and persisted deliveries."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from task_center import devices
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import TaskLease
from task_center.entrypoints.mcp.service import authenticate, dispatch, tool_visible, update_credential_scopes
from task_center.models import AuditEvent, Delivery, Task, UserWorkspace
from task_center.services import TaskService
from test_devices import KEY, call, register, client as device_client
from test_interactive_workbench import paired, get_task
from test_mcp import mcp_db, published_task
from test_office_plugin_contract import session_for
from test_plugin_pairing import APPROVAL, client, login, poll, start
from test_plugin_workbench import board, key

CLAIM = 'claim_task_direct'
BATCH = 'submit_results_batch'
SCOPE = 'workbench:claim'


@pytest.fixture
def delegated(client):
    headers = login(client)
    path, data, _ = start(client)
    client.post(path + '/approve', headers=headers, json=dict(APPROVAL, can_work=True, can_claim=True)).raise_for_status()
    return poll(client, data)['token']


def target(task):
    return dict(task_id=task['id'], expected_version=task['version'])


def delivery(task, **kwargs):
    return {**target(task), 'summary': task['title'] + '已完成', 'test_evidence': '复测两条样本，结果和原表一致',
            'delivery_review': '核对样本与导出结果', **kwargs}


def test_chat_claim_defers_subscription_without_losing_targeted_request(delegated, mcp_db):
    first = published_task(mcp_db, title='对话处理中')
    second = published_task(mcp_db, title='等待订阅', type='bug')
    doc = published_task(mcp_db, title='独立文档', type='document')
    worker = mcp_db['token']
    device = register(worker)
    with mcp_db['factory']() as db:
        db.add(UserWorkspace(user_id='alice', project_id='p1', local_directory='/work/p1'))
        db.commit()
    req = call(device_client(mcp_db, dispatcher=True), 'request_run', device_id=device['id'], **target(second))
    claim = call(delegated, CLAIM, **target(first))
    page = {t['id']:t for t in dispatch(worker,'list_my_tasks',{})['data']['items']}
    assert not page[second['id']]['dispatch']['available']
    assert page[doc['id']]['dispatch']['available']
    assert 'claim_task' not in get_task(worker,second)['allowed_actions']
    args = dict(**target(second), device_key=KEY, run_request_id=req['id'])
    # 先查列表后发生抢占时，写入也必须在同一事务内复核，并回滚定向标记。
    with pytest.raises(AppError) as exc:
        call(worker,'claim_task',**args)
    assert exc.value.code == 'WORKSPACE_BUSY'
    with mcp_db['factory']() as db:
        assert db.get(devices.RunRequest,req['id']).status == 'pending'
        assert db.get(Task,second['id']).status == 'todo'
    assert call(delegated,'submit_result',**delivery(claim,lease_id=claim['lease_id']))['status']=='pending_review'
    assert 'claim_task' in get_task(worker,second)['allowed_actions']
    assert call(worker,'claim_task',**args)['lease_id']


def test_subscription_prevents_second_chat_but_not_completed_delivery(delegated, mcp_db):
    first = published_task(mcp_db, title='订阅处理中')
    second = published_task(mcp_db, title='已完成的修复')
    worker = mcp_db['token']
    register(worker)
    with mcp_db['factory']() as db:
        db.add(UserWorkspace(user_id='alice', project_id='p1', local_directory='~/p1'))
        db.commit()
    running = call(worker,'claim_task',device_key=KEY,**target(first))
    row = next(r for r in board(delegated)['items'] if r['id']==second['id'])
    for info in (row,get_task(delegated,second)):
        assert not {CLAIM,'start_here'}.intersection(info['allowed_actions'])
        assert BATCH in info['allowed_actions']
    with pytest.raises(AppError) as exc:
        call(delegated,CLAIM,**target(second))
    assert exc.value.code=='WORKSPACE_BUSY'
    assert call(delegated,BATCH,items=[delivery(second)])['submitted']==1
    assert get_task(worker,first)['execution_lease']['lease_id']==running['lease_id']


def test_simultaneous_chat_and_subscription_claims_share_one_code_directory(delegated, mcp_db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    worker = mcp_db['token']
    register(worker)
    with mcp_db['factory']() as db:
        db.add(UserWorkspace(user_id='alice', project_id='p1', local_directory='/work/p1'))
        db.commit()
    chat = published_task(mcp_db,title='对话领取')
    auto = published_task(mcp_db,title='订阅领取')
    ready = Barrier(2)
    def compete(args):
        token, tool, task = args
        ready.wait(timeout=5)
        try:
            return call(token,tool,**task)['status']
        except AppError as error:
            return error.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(compete, [(delegated,CLAIM,target(chat)),
                                         (worker,'claim_task',dict(target(auto),device_key=KEY))]))
    assert sorted(results) == ['WORKSPACE_BUSY','in_progress']
    with mcp_db['factory']() as db:
        assert len(list(db.scalars(select(TaskLease).where(TaskLease.active)))) == 1


def test_explicit_codex_grant_only(client, paired, mcp_db):
    old, headers = paired
    path, _, _ = start(client)
    approval = dict(APPROVAL, can_claim=True)
    assert client.post(path+'/approve', headers=headers, json=approval).status_code == 422
    path, _, _ = start(client, 'claude')
    assert client.post(path+'/approve', headers=headers, json=dict(approval, can_work=True)).status_code == 403
    with pytest.raises(AppError):
        key(mcp_db, ['tasks:read', SCOPE])
    task = published_task(mcp_db)
    assert 'start_here' in board(old)['items'][0]['allowed_actions']
    assert CLAIM not in board(old)['items'][0]['allowed_actions']
    for token in (old, mcp_db['token']):
        for tool, args in [(CLAIM, target(task)), (BATCH, dict(items=[delivery(task)]))]:
            with pytest.raises(AppError) as error:
                call(token, tool, **args)
            assert error.value.code == 'FORBIDDEN'


async def test_direct_claim_and_submit_without_intent(delegated, mcp_db):
    token = delegated
    task = published_task(mcp_db)
    async with session_for(token) as session:
        tools = {t.name for t in (await session.list_tools()).tools}
        assert {CLAIM, BATCH, 'submit_result', 'review_delivery'} <= tools
        assert not tools.intersection({'claim_task','apply_task_decision','complete_task','publish_task'})
        assert {CLAIM,BATCH} <= set(board(token)['items'][0]['allowed_actions'])
        assert {CLAIM,BATCH} <= set(get_task(token,task)['allowed_actions'])
        args = dict(target(task), request_id='claim-one')
        result = await session.call_tool(CLAIM, args)
        assert not result.is_error
        claim = result.structured_content['data']
    assert claim['status'] == 'in_progress' and claim['version'] > task['version']
    assert 870 < (datetime.fromisoformat(claim['expires_at'])-datetime.now(timezone.utc)).total_seconds() <= 900
    assert dispatch(token, CLAIM, args)['data'] == claim
    assert CLAIM not in board(token)['items'][0]['allowed_actions']
    assert CLAIM not in get_task(token,task)['allowed_actions']
    assert BATCH in get_task(token,task)['allowed_actions']
    assert BATCH in board(token)['items'][0]['allowed_actions']
    with pytest.raises(AppError) as busy:
        call(token, CLAIM, **target(claim))
    assert busy.value.code == 'LEASE_CONFLICT'
    submission = delivery(claim, lease_id=claim['lease_id'])
    review = {k:submission[k] for k in ('task_id','expected_version','lease_id','summary')}
    assert dispatch(token, 'review_delivery', review)['data']['quality_warnings'] == []
    assert call(token, 'submit_result', **submission)['status'] == 'pending_review'
    assert BATCH not in get_task(token,task)['allowed_actions']
    with pytest.raises(AppError):
        dispatch(token, CLAIM, args)
    with mcp_db['factory']() as db:
        audit, = db.scalars(select(AuditEvent).where(AuditEvent.action=='agent.workbench.claim_task_direct'))
        assert audit.actor_id == 'alice' and audit.details['task_id'] == task['id']
        assert claim['lease_id'] not in str(audit.details)


def test_owner_can_change_delegation_and_revoke_without_repairing(paired, mcp_db):
    token, _ = paired
    with mcp_db['factory']() as db:
        credential, agent = authenticate(db, token)
        original = list(credential.scopes)
        change = dict(scopes=original+[SCOPE], expected_scopes=original)
        for actor in (agent, mcp_db['admin']):
            with pytest.raises(AppError):
                update_credential_scopes(db, actor, credential.id, change)
        with pytest.raises(AppError):
            update_credential_scopes(db, mcp_db['alice'], credential.id, dict(change,scopes=original+[SCOPE,'tasks:manage']))
        result = update_credential_scopes(db, mcp_db['alice'], credential.id, change)
        assert set(result['scopes']) == set(original) | {SCOPE}
        assert tool_visible(CLAIM, credential)
        with pytest.raises(AppError) as stale:
            update_credential_scopes(db, mcp_db['alice'], credential.id, change)
        assert stale.value.code == 'VERSION_CONFLICT'
    task = published_task(mcp_db)
    claim = call(token, CLAIM, **target(task))
    with mcp_db['factory']() as db:
        update_credential_scopes(db, mcp_db['alice'], result['id'], dict(scopes=original, expected_scopes=result['scopes']))
        assert not db.get(TaskLease, claim['lease_id']).active
    with pytest.raises(AppError):
        call(token, CLAIM, **target(claim))
    assert 'start_here' in board(token)['items'][0]['allowed_actions']


def test_f11_handover_rechecks_single_and_batch(delegated, mcp_db):
    from task_center.models import TaskCollaborator, User
    task=published_task(mcp_db,title='交接前核对')
    good=published_task(mcp_db,title='可独立办理')
    with mcp_db['factory']() as db:
        db.get(Task,task['id']).assignee_id='admin'
        db.add(TaskCollaborator(task_id=task['id'],user_id='alice'))
        db.commit()
    held=call(delegated,CLAIM,**target(task))
    with mcp_db['factory']() as db:
        db.get(User,'admin').role='viewer'
        db.commit()
    data=delivery(held,lease_id=held['lease_id'])
    with pytest.raises(AppError) as failure:
        dispatch(delegated,'submit_result',dict(data,request_id='blocked'))
    assert failure.value.code=='ASSIGNMENT_BLOCKED'
    result=dispatch(delegated,BATCH,dict(request_id='handover',items=[data,delivery(good)]))['data']
    assert result['submitted']==1 and result['items'][0]['code']=='ASSIGNMENT_BLOCKED'
    with mcp_db['factory']() as db:
        assert not db.scalar(select(Delivery).filter_by(task_id=task['id']))


def test_batch_isolates_failures_rolls_back_claims_and_replays_once(delegated, mcp_db):
    first, stale, other, last = [published_task(mcp_db, title=t) for t in ('第一项','变更','已被领取','最后一项')]
    missing = published_task(mcp_db, title='文件缺失', require_file=True)
    unconfirmed = published_task(mcp_db, title='尚未允许执行', human_confirm=False)
    held = call(mcp_db['token'], 'claim_task', **target(other))
    last_claim = call(delegated, CLAIM, **target(last))
    args = dict(request_id='several', items=[
        delivery(first), delivery(stale,expected_version=999), delivery(missing), delivery(held),
        delivery(unconfirmed), delivery(last_claim, lease_id=last_claim['lease_id'])])
    result = dispatch(delegated, BATCH, args)
    assert dispatch(delegated, BATCH, args) == result
    assert result['data']['submitted'] == 2
    rows = result['data']['items']
    assert [r['task_id'] for r in rows] == [a['task_id'] for a in args['items']]
    assert [r.get('code') for r in rows] == [None,'VERSION_CONFLICT','REQUIRED_FILE_MISSING','LEASE_CONFLICT','NOT_FOUND',None]
    assert 'lease_id' not in str(rows)
    for row in (rows[0], rows[-1]):
        assert row['ok'] and row['status'] == 'pending_review' and row['delivery_version'] == 1
        assert row['delivery_id']
    with pytest.raises(AppError) as conflict:
        dispatch(delegated, BATCH, dict(args, items=[delivery(first)]))
    assert conflict.value.code == 'IDEMPOTENCY_KEY_REUSED'
    with mcp_db['factory']() as db:
        assert {d.task_id for d in db.scalars(select(Delivery))} == {first['id'],last['id']}
        assert db.get(TaskLease, held['lease_id']).active
        for task in (stale, missing, unconfirmed):
            current = db.get(Task, task['id'])
            assert (current.status,current.version) == ('todo',task['version'])
            assert not db.scalar(select(TaskLease).where(TaskLease.task_id == task['id']))
        service = TaskService(db,mcp_db['alice'])
        service.action(first['id'],'set_ai_execution',dict(expected_version=rows[0]['version'], ai_execution_confirmed=False))
    with pytest.raises(AppError):
        dispatch(delegated, BATCH, args)


def test_batch_rejects_duplicates_stale_leases_and_missing_evidence(delegated, mcp_db):
    task = published_task(mcp_db)
    with pytest.raises(AppError) as duplicate:
        call(delegated, BATCH, items=[delivery(task),delivery(task)])
    assert duplicate.value.code == 'VALIDATION_ERROR'
    for patch in (dict(test_evidence=' '),dict(delivery_review=' '),dict(lease_id='invalid')):
        row, = call(delegated, BATCH, items=[delivery(task, **patch)])['items']
        assert not row['ok']
        assert get_task(delegated,task)['status']=='todo'
    with pytest.raises(AppError):
        call(delegated, CLAIM, **target(task), lease_seconds=3600)
    with pytest.raises(AppError):
        call(delegated,'claim_task', **target(task))


def test_direct_claim_honors_reservations_dependencies_and_unconfirmed_tasks(delegated, mcp_db):
    dependency = published_task(mcp_db, title='待验收前置')
    blocked = published_task(mcp_db, title='有前置', dependency_ids=[dependency['id']])
    unconfirmed = published_task(mcp_db, title='未授权', human_confirm=False)
    device = register(mcp_db['token'])
    with mcp_db['factory']() as db:
        devices.request_run(dependency['id'], dict(request_id='reserved', device_id=device['id'],
                           expected_version=dependency['version']),db,mcp_db['alice'])
    for task,code in ((dependency,'RUN_RESERVED'),(blocked,'DEPENDENCY_BLOCKED'),(unconfirmed,'NOT_FOUND')):
        with pytest.raises(AppError) as error:
            call(delegated, CLAIM, **target(task))
        assert error.value.code == code
    assert not any(CLAIM in row['allowed_actions'] for row in board(delegated)['items'])


def test_full_delegation_via_settings_authorize_submit_and_separate_accept(client, paired, mcp_db):
    from task_center.entrypoints.mcp.api import router
    token, headers = paired
    client.app.include_router(router)
    with mcp_db['factory']() as db:
        credential, _ = authenticate(db, token)
        path = '/api/v1/agent-credentials/' + credential.id + '/scopes'
        original = list(credential.scopes)
    extras = [SCOPE,'workbench:author','workbench:decide','tasks:create','tasks:dispatch','workspace:read']
    change = dict(scopes=original+extras, expected_scopes=original)
    assert client.patch(path, json=change).status_code == 403
    reply = client.patch(path, json=change, headers=headers)
    assert reply.status_code == 200 and reply.json()['project_ids'] == ['p1']
    assert set(reply.json()['scopes']) == set(original+extras)
    granted = dispatch(token, 'get_integration_capabilities', {})['data']['tools']
    assert {CLAIM,BATCH,'apply_task_decision','publish_task','edit_task','get_workspace_section',
            'request_run','create_task'} <= set(granted)
    assert 'claim_task' not in granted and 'complete_task' not in granted
    task = published_task(mcp_db, human_confirm=False, acceptor_id='alice')
    approved = call(token,'apply_task_decision', **target(task), action='authorize')
    row, = call(token, BATCH, items=[delivery(task,expected_version=approved['version'])])['items']
    assert row['status'] == 'pending_review'
    assert call(token, 'apply_task_decision', task_id=task['id'], expected_version=row['version'],
                delivery_id=row['delivery_id'], action='accept')['status'] == 'accepted'


def test_warning_does_not_consume_held_lease_or_leave_a_new_lease(delegated, mcp_db):
    one = published_task(mcp_db, title='已领取')
    two = published_task(mcp_db, title='尚未领取')
    ok = published_task(mcp_db, title='已复核')
    claim = call(delegated, CLAIM, **target(one))
    flagged = [delivery(claim, lease_id=claim['lease_id'], summary='希望以上对你有所帮助'),
               delivery(two, summary='[待填写]')]
    result = call(delegated, BATCH, items=flagged+[delivery(ok)])
    assert result['submitted'] == 1 and result['failed'] == 2
    for row in result['items'][:2]:
        assert row['code']=='REVIEW_REQUIRED' and row['quality_warnings']
    assert get_task(delegated,one)['execution_lease']['lease_id']==claim['lease_id']
    assert not get_task(delegated,two)['execution_lease']
    assert call(delegated, BATCH, items=[delivery(claim, lease_id=claim['lease_id']),delivery(two)])['submitted']==2


def test_attachment_stays_bound_to_task_and_lease(delegated, mcp_db, tmp_path, monkeypatch):
    from task_center.core import database
    from task_center.models import File
    monkeypatch.setattr(database, 'DATA_DIR', tmp_path)
    (tmp_path/'files').mkdir(exist_ok=True)
    (tmp_path/'files'/'example').write_text('核对两份样本，差异为零',encoding='utf-8')
    task = published_task(mcp_db, title='有附件',require_file=True)
    with mcp_db['factory']() as db:
        db.add(File(id='own',storage_key='example',task_id=task['id'],created_by='alice',kind='output',
                    filename='核对.txt',ready=True))
        db.commit()
    row, = call(delegated,BATCH,items=[delivery(task,file_ids=['own'])])['items']
    assert row['code']=='LEASE_REQUIRED'
    claim=call(delegated,CLAIM,**target(task))
    args=delivery(claim,lease_id=claim['lease_id'],file_ids=['own'])
    review = dispatch(delegated,'review_delivery',{k:args[k] for k in ('task_id','expected_version','lease_id','summary','file_ids')})
    assert review['data']['file_count']==1
    other = published_task(mcp_db, title='其他附件任务')
    second = call(delegated,CLAIM,**target(other))
    rows = call(delegated,BATCH,items=[delivery(second,lease_id=second['lease_id'],file_ids=['own']),args])['items']
    assert not rows[0]['ok'] and rows[1]['ok']
    with mcp_db['factory']() as db:
        assert db.get(Delivery,rows[1]['delivery_id']).file_ids == ['own']
        assert db.get(TaskLease,second['lease_id']).active


async def test_fourteen_deliveries_one_mcp_batch_without_confirmation_tickets(client, mcp_db):
    from task_center.workbench_models import TaskIntent
    headers = login(client)
    path, data, _ = start(client)
    full = dict(project_ids=[], all_projects=True, can_create=True, can_dispatch=True, can_work=True,
                can_claim=True, can_author=True, can_decide=True, can_read_workspace=True, trust_http=False)
    assert client.post(path+'/approve', headers=headers, json=full).status_code == 200
    token = poll(client,data)['token']
    tasks = [published_task(mcp_db,title=f'样本核查 {i}',human_confirm=False) for i in range(14)]
    async with session_for(token, '2026-07-28') as session:
        items = []
        for task in tasks:
            result = await session.call_tool('apply_task_decision', dict(target(task),action='authorize',
                                                                        request_id='auth-'+task['id']))
            assert not result.is_error
            items.append(delivery(task,expected_version=result.structured_content['data']['version']))
        args = dict(request_id='batch-14',items=items)
        result = await session.call_tool(BATCH,args)
        assert not result.is_error
        assert result.structured_content['data']['submitted'] == 14
        assert (await session.call_tool(BATCH,args)).structured_content == result.structured_content
    with mcp_db['factory']() as db:
        assert db.query(TaskIntent).count() == 0
        assert db.query(Delivery).count() == db.query(Task).filter_by(status='pending_review').count() == 14
        assert db.query(TaskLease).filter_by(active=True).count() == 0


def test_no_direct_claim_or_batch_until_handoff_received(delegated, mcp_db):
    from test_handoff import stop_args
    task = published_task(mcp_db)
    claim = call(delegated, CLAIM, **target(task))
    proof = stop_args(delegated, dict(target(claim),lease_id=claim['lease_id']))
    call(delegated, 'confirm_handoff_stop', **proof)
    actions = board(delegated)['items'][0]['allowed_actions']
    assert 'resume_here' in actions and not {CLAIM,BATCH}.intersection(actions)
    assert not {CLAIM,BATCH}.intersection(get_task(delegated,task)['allowed_actions'])
    with pytest.raises(AppError):
        call(delegated, CLAIM, **target(claim))
    row, = call(delegated, BATCH, items=[delivery(claim)])['items']
    assert not row['ok']
    assert not get_task(delegated,task)['execution_lease']


def test_revoking_direct_claim_keeps_separately_confirmed_lease(client, paired, mcp_db):
    from test_interactive_workbench import here
    token, headers = paired
    with mcp_db['factory']() as db:
        credential, _ = authenticate(db,token)
        original = list(credential.scopes)
        update_credential_scopes(db,mcp_db['alice'],credential.id,dict(expected_scopes=original,scopes=original+[SCOPE]))
    direct = published_task(mcp_db,title='直接领取')
    manual = published_task(mcp_db,title='经确认领取')
    assert client.post(here(token,manual),headers=headers,json={}).status_code==200
    call(token,CLAIM,**target(direct))
    with mcp_db['factory']() as db:
        update_credential_scopes(db,mcp_db['alice'],credential.id,dict(expected_scopes=original+[SCOPE],scopes=original))
    assert not get_task(token,direct)['execution_lease']
    assert get_task(token,manual)['execution_lease']['owned_by_me']
