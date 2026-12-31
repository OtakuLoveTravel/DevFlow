"""Independent devices compete for a real SQLite lease. No live clients or credentials."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.devices import (Device, RunRequest, device_action, request_run, cancel_run,
                                 devices, timestamp)
from task_center.entrypoints.mcp.models import TaskLease
from task_center.personal_work import SubmitOwn, handle_own
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import Task, UserWorkspace
from test_agent_runner import setup_runner, run
from test_mcp import mcp_db, published_task

KEY = 'a' * 32


def client(ctx, *, dispatcher=False):
    scopes = ['tasks:read', 'workbench:read', 'tasks:dispatch'] if dispatcher else [
        'tasks:read', 'tasks:claim', 'tasks:write', 'results:submit']
    with ctx['factory']() as db:
        return issue_credential(db,ctx['admin'],{'name':'设备','user_id':'alice',
            'project_ids':['p1'],'scopes':scopes})['token']


def call(token,tool,**args):
    return dispatch(token,tool,{'request_id':str(uuid4()), **args})['data']


def register(token, **overrides):
    return call(token,'device_heartbeat',**{'name':'测试设备','client':'codex','version':'1.0.0',
        'capabilities':['execute'], 'enabled':True,'device_key':KEY,**overrides})


def check_error(code, func, *args, **kwargs):
    with pytest.raises(AppError) as e:
        func(*args,**kwargs)
    assert e.value.code == code


def action(ctx,device,operation,principal='alice'):
    with ctx['factory']() as db:
        return device_action(device['id'],operation,db,ctx[principal])


@pytest.mark.parametrize('project,same_device,extend', [
    ('p1', True, True), ('p1', False, True), ('p2', True, True), ('p2', False, False),
])
def test_only_live_requests_waiting_for_the_workspace_or_device_keep_their_place(
        mcp_db, project, same_device, extend):
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.models import ProjectMember, ProjectTeam
    worker = mcp_db['token']
    plugin = client(mcp_db, dispatcher=True)
    target = worker if same_device else client(mcp_db)
    if not same_device:
        register(worker)
    device = register(target)
    with mcp_db['factory']() as db:
        db.add(UserWorkspace(user_id='alice', project_id='p1', local_directory='/work/p1'))
        if project=='p2':
            db.add(ProjectMember(project_id='p2', user_id='alice', role='member'))
            db.add(ProjectTeam(project_id='p2', team_id='team1'))
            db.add(UserWorkspace(user_id='alice', project_id='p2', local_directory='/work/p2'))
            db.get(AgentCredential, mcp_db['credential_id']).project_ids=['p1','p2']
        db.commit()
    first = published_task(mcp_db, title='在途开发', project_id=project)
    active = call(worker, 'claim_task', task_id=first['id'], expected_version=first['version'], device_key=KEY)
    requests = {}
    names = ['waiting','expired','changed','failed']
    if same_device:  # 主执行器另有文档上传权限。
        names.append('document')
    for name in names:
        task = published_task(mcp_db, title=name, type='document' if name=='document' else 'development')
        requests[name] = call(plugin, 'request_run', task_id=task['id'], expected_version=task['version'],
                              device_id=device['id'])['id']
    soon = timestamp(60)
    with mcp_db['factory']() as db:
        for name, ident in requests.items():
            request = db.get(RunRequest, ident)
            request.expires_at = timestamp(-1) if name=='expired' else soon
            if name=='changed':
                db.get(Task,request.task_id).version += 1
            if name=='failed':
                request.reason = '预检失败'
        db.commit()
    action(mcp_db,device,'pause')
    register(target)
    with mcp_db['factory']() as db:
        assert db.get(RunRequest, requests['waiting']).expires_at == soon
    action(mcp_db,device,'resume')
    register(target)
    with mcp_db['factory']() as db:
        waiting = db.get(RunRequest, requests['waiting'])
        assert waiting.status == 'pending'
        if extend:
            assert waiting.expires_at > timestamp(40*60)
        else:
            assert waiting.expires_at == soon
        assert db.get(RunRequest, requests['expired']).expires_at < timestamp()
        for name in requests.keys() - {'waiting','expired'}:
            assert db.get(RunRequest, requests[name]).expires_at == soon
        waiting.expires_at = soon
        db.commit()
    call(worker,'release_claim',task_id=first['id'],lease_id=active['lease_id'],lease_version=active['lease_version'])
    register(target)
    with mcp_db['factory']() as db:
        assert db.get(RunRequest, requests['waiting']).expires_at == soon


def test_workbench_batches_dispatch_and_filters_device_authorizations(mcp_db):
    from sqlalchemy import event, insert
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.models import Delivery
    token = client(mcp_db, dispatcher=True)
    device = register(mcp_db['token'])
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).task_types = ['ticket']
        db.execute(insert(Task),[dict(id=f'b{i}',number=f'B{i}',title='分派测试',
            project_id='p1',owner_team_id='team1',status='in_progress',created_by='admin',
            assignee_id='alice',type='ticket' if i%2 else 'bug',
            ai_confirmations={'alice':{'at':timestamp(),'instructions':'核对结果'}}) for i in range(100)])
        db.execute(insert(Delivery),[dict(id=f'version{v}',version=v,task_id='b1',created_by='alice',
            summary='核对记录',file_ids=[f'private-file-{v}'],links=[{'url':f'https://private.test/{v}'}])
            for v in (1,2)])
        db.commit()
        def measure(limit):
            queries=[]
            def count(*args):
                queries.append(1)
            event.listen(db.bind, 'before_cursor_execute', count)
            try:
                page = dispatch(token,'get_workbench',{'view':'execute','limit':limit})['data']
            finally:
                event.remove(db.bind, 'before_cursor_execute', count)
            return page, len(queries)
        _, small = measure(1)
        page, large = measure(100)
    assert large <= small + 3
    assert len(page['items'])==100
    for row in page['items']:
        allowed = row['type']=='ticket'
        assert ('request_run' in row['allowed_actions'])==allowed
        assert row['dispatch_device_ids']==([device['id']] if allowed else [])
    current=next(row['delivery'] for row in page['items'] if row['id']=='b1')
    assert current['file_count']==current['link_count']==1
    assert current['attachments_changed'] and current['links_changed']
    assert 'private-file' not in str(page) and 'private.test' not in str(page)


def test_directed_claim_is_exclusive_versioned_and_idempotent(mcp_db):
    ctx = mcp_db
    task = published_task(ctx)
    token, plugin = ctx['token'], client(ctx,dispatcher=True)
    device = register(token)
    args = {'task_id':task['id'],'expected_version':task['version']}
    row, = dispatch(plugin, 'get_workbench', {'view':'execute'})['data']['items']
    assert 'request_run' in row['allowed_actions'] and row['dispatch_device_ids']==[device['id']]
    detail = dispatch(plugin, 'get_task', {'task_id':task['id']})['data']
    assert 'request_run' in detail['allowed_actions'] and detail['dispatch_device_ids']==row['dispatch_device_ids']
    check_error('FORBIDDEN', call,token,'request_run',**args,device_id=device['id'])
    attempt = dict(**args, device_id=device['id'],request_id='r1')
    req = call(plugin,'request_run',**attempt)
    assert call(plugin,'request_run',**attempt) == req
    assert req['status'] == 'pending'
    pending, = dispatch(plugin, 'get_workbench', {'view':'execute'})['data']['items']
    assert 'request_run' not in pending['allowed_actions'] and 'cancel_run' in pending['allowed_actions']
    assert pending['dispatch_device_ids']==[]
    detail = dispatch(plugin, 'get_task', {'task_id':task['id']})['data']
    assert 'cancel_run' in detail['allowed_actions'] and 'request_run' not in detail['allowed_actions']
    assert register(token)['has_pending']
    assert KEY not in str(dispatch(plugin,'list_devices')['data'])
    check_error('DEVICE_CONFLICT', register,token,device_key='b'*32)
    check_error('RUN_RESERVED',call,client(ctx),'claim_task',**args)
    check_error('RUN_RESERVED',call,token,'claim_task',**args,device_key=KEY)
    check_error('DEVICE_CONFLICT',call,token,'claim_task',**args,run_request_id=req['id'])
    def claim(i):
        try:
            return call(token,'claim_task',**args,device_key=KEY,run_request_id=req['id'])['lease_id']
        except AppError as error:
            return error.code
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(claim,range(2)))
    with ctx['factory']() as db:
        lease = db.scalar(select(TaskLease))
        assert lease and lease.active and responses.count(lease.id) == 1
        assert db.get(RunRequest,req['id']).status == 'claimed'
    check_error('LEASE_CONFLICT',call,plugin,'cancel_run',task_id=task['id'],run_request_id=req['id'])
    action(ctx,device,'disconnect')
    check_error('UNAUTHENTICATED', register,token)
    with ctx['factory']() as db:
        assert not db.scalar(select(TaskLease)).active


def test_device_controls_offline_expiry_cancel_and_reassign(mcp_db):
    ctx = mcp_db
    task = published_task(ctx)
    token, other = ctx['token'],client(ctx)
    device = register(token)
    args = dict(device_id=device['id'], expected_version=task['version'],request_id='web')
    def request(**overrides):
        with ctx['factory']() as db:
            return request_run(task['id'],{**args,**overrides},db,ctx['alice'])
    check_error('NOT_FOUND',action,ctx,device,'disconnect','admin')
    check_error('VERSION_CONFLICT', request, expected_version=1)
    action(ctx,device,'pause')
    check_error('DEVICE_DISABLED',request)
    action(ctx,device,'resume')
    with ctx['factory']() as db:
        db.get(Device,device['id']).last_seen_at = timestamp(-190)
        db.commit()
    check_error('DEVICE_OFFLINE',request)
    register(token)
    action(ctx,device,'directed')
    claim = dict(task_id=task['id'],expected_version=task['version'])
    check_error('RUN_REQUIRED',call,token,'claim_task',**claim,device_key=KEY)
    req = request()
    assert request() == req
    with ctx['factory']() as db:
        db.get(RunRequest,req['id']).expires_at = timestamp(-1)
        db.commit()
        assert devices(db,ctx['alice'])['requests'][0]['status'] == 'expired'
    check_error('RUN_RESERVED',call,other,'claim_task',**claim)
    check_error('RUN_RESERVED',call,token,'claim_task',**claim,device_key=KEY,run_request_id=req['id'])
    second = request(request_id='web2')
    failed = call(token,'report_preflight',task_id=task['id'],run_request_id=second['id'],
                  device_key=KEY,reason='WORKSPACE_NOT_CONFIGURED')
    assert failed['status'] == 'failed'
    check_error('RUN_RESERVED',call,other,'claim_task',**claim)
    with ctx['factory']() as db:
        assert cancel_run(second['id'],db,ctx['alice'])['status'] == 'cancelled'
    assert call(other,'claim_task',**claim)['lease_id']


@pytest.mark.parametrize('state', ['pending', 'failed', 'claimed', 'collaborator', 'legacy'])
def test_reassign_releases_only_departed_executor_unclaimed_request(mcp_db, state):
    from task_center.core.security import principal_for_user
    from task_center.models import AuditEvent, ProjectMember, User
    from task_center.services import TaskService

    ctx = mcp_db
    task = published_task(ctx)
    token = ctx['token']
    device = register(token)
    tid = task['id']
    with ctx['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        req = request_run(tid, dict(device_id=device['id'], expected_version=task['version'],
                                    request_id='dispatch'), db, ctx['alice'])
    if state == 'failed':
        call(token, 'report_preflight', task_id=tid, run_request_id=req['id'],
             device_key=KEY, reason='WORKSPACE_NOT_CONFIGURED')
    if state == 'claimed':
        call(token, 'claim_task', task_id=tid, expected_version=task['version'],
             device_key=KEY, run_request_id=req['id'])

    with ctx['factory']() as db:
        manager = TaskService(db, ctx['admin'])
        version = manager.get_task(tid)['version']
        def reassign(version, collaborators):
            return manager.action(tid, 'reassign', dict(assignee_id='bob', collaborator_ids=collaborators,
                                                        expected_version=version, reason='改由乙处理'))
        if state == 'legacy':
            old = db.get(Task, tid)
            old.assignee_id = 'bob'
            old.version += 1
            db.commit()
        else:
            check_error('VERSION_CONFLICT', reassign, version - 1, [])
            db.rollback()
            assert db.get(RunRequest, req['id']).status == ('pending' if state == 'collaborator' else state)
            if state == 'pending':
                db.info['defer_commit'] = True
                reassign(version, [])
                assert db.get(RunRequest, req['id']).status == 'cancelled'
                db.rollback()
                db.info.pop('defer_commit')
                assert db.get(RunRequest, req['id']).status == 'pending'
                assert db.get(Task, tid).assignee_id == 'alice'
            updated = reassign(version, ['alice'] if state == 'collaborator' else [])
            if state == 'collaborator':
                assert updated['execution_reserved'] and db.get(RunRequest, req['id']).status == 'pending'
                reassign(updated['version'], [])

        request = db.get(RunRequest, req['id'])
        expected = {'claimed':'claimed', 'legacy':'pending'}.get(state, 'cancelled')
        assert request.status == expected
        if expected == 'cancelled':
            assert '改派' in request.reason
            audit = db.scalars(select(AuditEvent).where(AuditEvent.action=='agent.device.cancel_reassigned')).one()
            assert audit.details['run_request_id'] == req['id']
        if state == 'pending':
            back = manager.action(tid, 'reassign', dict(assignee_id='alice', collaborator_ids=[],
                                  expected_version=updated['version'], reason='改回甲核对'))
            assert not back['execution_reserved'] and request.status == 'cancelled'
            reassign(back['version'], [])
        bob = principal_for_user(db.get(User, 'bob'))
        row = TaskService(db, bob).get_task(tid)
        if state == 'claimed':
            from test_orchestration import act
            assert row['execution_reserved'] and 'submit_own' not in row['allowed_actions']
            check_error('EXECUTION_RESERVED', handle_own, db, bob, tid, SubmitOwn(
                expected_version=row['version'], request_id='submit-bob', summary='乙交付'))
            act(ctx, row, action='verify_stop', reason='原设备确认停止并已同步', stopped_clean_pushed=True)
            act(ctx, row, action='flow_reset', reason='已复核，恢复办理')
            db.expire_all()
            row = TaskService(db, bob).get_task(tid)
        assert not row['execution_reserved']
        if state == 'legacy':
            # 存量的旧请求在甲重新接手时也不应复活。
            back = manager.action(tid, 'reassign', dict(assignee_id='alice', collaborator_ids=[],
                                  expected_version=row['version'], reason='改回甲'))
            assert not back['execution_reserved'] and request.status == 'cancelled'
            row = reassign(back['version'], [])
        result = handle_own(db, bob, tid, SubmitOwn(expected_version=row['version'],
                            request_id='submit-bob', summary='乙交付'))
        assert result['status'] == 'pending_review'


@pytest.mark.parametrize('state', ['pending', 'failed', 'legacy', 'claimed', 'login_only', 'rollback'])
def test_viewer_reservation_handover(mcp_db, state):
    from task_center.api import patch_user
    from task_center.dependency_replacement import replace, Replacement
    from task_center.devices import reservation
    from task_center.models import ProjectMember, User, AuditEvent
    from task_center.services import TaskService

    ctx = mcp_db
    device = register(ctx['token'])
    old = published_task(ctx, title='原样件')
    alt = published_task(ctx, title='替代样件')
    task = published_task(ctx, title='复核', dependency_ids=[] if state == 'claimed' else [old['id']])
    tid = task['id']
    with ctx['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        req = request_run(tid, dict(device_id=device['id'], expected_version=task['version'],
                                    request_id='queue'), db, ctx['alice'])
        if state == 'claimed':
            call(ctx['token'], 'claim_task', task_id=tid, expected_version=task['version'],
                 device_key=KEY, run_request_id=req['id'])
        if state == 'failed':
            call(ctx['token'], 'report_preflight', task_id=tid, run_request_id=req['id'],
                 device_key=KEY, reason='WORKSPACE_NOT_CONFIGURED')
        svc = TaskService(db, ctx['admin'])
        svc.action(old['id'], 'cancel', dict(expected_version=old['version'], reason='撤回'))
        if state == 'rollback':
            with pytest.raises(AppError) as error:
                patch_user('alice', {'role':'viewer', 'skills':'非法值'}, ctx['admin'], db)
            assert error.value.code == 'VALIDATION_ERROR'
            db.rollback()
            assert db.get(User, 'alice').role != 'viewer'
            assert reservation(db, tid).status == 'pending'
            assert not db.scalar(select(AuditEvent).filter_by(action='agent.device.cancel_ineligible'))
            return
        if state == 'legacy':
            db.get(User, 'alice').role = 'viewer'
            db.commit()
            assert reservation(db, tid) is None
            assert not svc.get_task(tid)['execution_reserved']
        else:
            patch_user('alice', {'active':False} if state == 'login_only' else {'role':'viewer'},
                       ctx['admin'], db)
            row = db.get(RunRequest, req['id'])
            if state in ('claimed', 'login_only'):
                assert row.status == ('claimed' if state == 'claimed' else 'pending')
                if state == 'login_only':
                    assert svc.get_task(tid)['execution_reserved']
                return
            assert row.status == 'cancelled'
            assert db.scalar(select(AuditEvent).filter_by(action='agent.device.cancel_ineligible'))
        changed = svc.action(tid, 'reassign', dict(expected_version=task['version'], assignee_id='bob',
                             collaborator_ids=['alice'], reason='交接'))
        assert db.get(RunRequest, req['id']).status == 'cancelled'
        assert not changed['execution_reserved'] and 'alice' in changed['collaborator_ids']
        updated = replace(db, ctx['admin'], tid, Replacement(
            request_id='swap', expected_version=changed['version'], old_dependency_id=old['id'],
            new_dependency_id=alt['id'], replacement_version=alt['version'], reason='替换样件'))
        assert updated['dependency_ids'] == [alt['id']]


def test_interactive_device_cannot_execute_or_be_selected(mcp_db):
    ctx = mcp_db
    token = ctx['token']
    task = published_task(ctx)
    device = call(token,'device_heartbeat',name='交互',client='codebuddy-ide',version='2',
                  capabilities=['workbench'],enabled=False)
    check_error('DEVICE_DISABLED',action,ctx,device,'automatic')
    args = dict(task_id=task['id'],expected_version=task['version'])
    check_error('DEVICE_DISABLED',call,token,'claim_task',**args)
    check_error('DEVICE_DISABLED',call,client(ctx,dispatcher=True),'request_run',**args,device_id=device['id'])


@pytest.mark.parametrize('changed',['version','revoke'])
def test_changed_task_invalidates_request(mcp_db, changed):
    from task_center.services import TaskService
    ctx = mcp_db
    token = ctx['token']
    task = published_task(ctx)
    device = register(token)
    args = dict(task_id=task['id'],expected_version=task['version'])
    req = call(client(ctx,dispatcher=True),'request_run',**args,device_id=device['id'])
    with ctx['factory']() as db:
        if changed == 'revoke':
            TaskService(db,ctx['alice']).action(task['id'],'set_ai_execution',{
                'expected_version':task['version'],'ai_execution_confirmed':False})
        else:
            db.get(Task,task['id']).version += 1
            db.commit()
            args['expected_version'] += 1
    check_error('NOT_FOUND' if changed=='revoke' else 'RUN_RESERVED',call,token,'claim_task',
                **args,device_key=KEY,run_request_id=req['id'])


@pytest.mark.parametrize('case',['ok','no_mapping','paused','v1'])
def test_runner_registers_and_preflights_before_claim(setup_runner,case):
    runner,platform,repo,clock = setup_runner
    original = platform.call
    async def supports():
        return case != 'v1'
    async def device_call(name,args):
        if name in ('device_heartbeat','report_preflight'):
            platform.calls.append((name,args))
            return {'paused':case=='paused','enabled':True}
        return await original(name,args)
    platform.supports_devices = supports
    platform.call = device_call
    if case != 'v1':
        platform.task['dispatch'] = {'available':True,'run_request_id':'targeted'}
    if case == 'no_mapping':
        runner.config['projects'] = {}
    result = run(runner.scan())
    calls = dict(platform.calls)
    if case == 'ok':
        assert calls['claim_task']['run_request_id'] == 'targeted'
        assert calls['claim_task']['device_key'] == calls['device_heartbeat']['device_key']
    if case == 'no_mapping':
        assert 'WORKSPACE_NOT_CONFIGURED' in calls['report_preflight']['reason']
    if case == 'v1':
        assert 'device_key' not in calls['claim_task']
    assert bool(result['dispatches']) == (case in ('ok','v1'))


@pytest.mark.asyncio
async def test_device_discovery_real_mcp_and_web_roundtrip(mcp_db, setup_runner):
    import httpx2
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from task_center.agent_runner.client import connect
    from task_center.core.database import get_db
    from task_center.core.security import get_principal
    from task_center.devices import router
    from task_center.entrypoints.mcp.server import create_mcp_app

    ctx = mcp_db
    task = published_task(ctx)
    app = FastAPI()
    app.include_router(router)
    mcp = create_mcp_app()
    app.mount('/mcp',mcp)
    app.dependency_overrides[get_principal] = lambda:ctx['alice']
    def session():
        with ctx['factory']() as db:
            yield db
    app.dependency_overrides[get_db] = session
    runner,_,_,clock = setup_runner
    async with mcp.session_manager.run(), httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),
            headers={'Authorization':'Bearer '+ctx['token']}) as http:
        async with connect('http://testserver/mcp',ctx['token'],http_client=http) as platform:
            runner.platform = platform
            await runner.supervise()
            with TestClient(app) as web:
                info = web.get('/api/v1/devices').json()['devices'][0]
                assert info['enabled'] and info['online']
                url = f"/api/v1/tasks/{task['id']}/request-run"
                req = web.post(url,json={'device_id':info['id'],'expected_version':task['version'],
                                       'request_id':'test-web-to-device'}).json()
                assert req['status'] == 'pending'
                clock[0] += 60
                assert (await runner.device_heartbeat())['has_pending']
                page = await platform.call('list_my_tasks',{})
                dispatch_info = page['items'][0]['dispatch']
                assert dispatch_info['available'] and dispatch_info['run_request_id'] == req['id']
                await runner.preflight_failure(page['items'][0],'GIT_BRANCH_MISMATCH')
                info = web.get('/api/v1/devices').json()['requests'][0]
                assert info['status'] == 'pending' and 'GIT_BRANCH_MISMATCH' in info['reason']
                assert info['expires_at'] == req['expires_at']
                next_page = await platform.call('list_my_tasks',{})
                assert next_page['items'][0]['dispatch']==dispatch_info
                assert web.post(f"/api/v1/run-requests/{req['id']}/cancel").json()['status'] == 'cancelled'


def test_device_migration_upgrade_and_rollback(tmp_path):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/devices.sqlite3')
    command.upgrade(cfg, '0027')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    before = set(inspect(engine).get_table_names())
    command.upgrade(cfg, '0028')
    assert set(inspect(engine).get_table_names()) - before == {'agent_devices','agent_run_requests'}
    with engine.connect() as connection:
        assert connection.exec_driver_sql('PRAGMA foreign_key_check').all() == []
    command.downgrade(cfg,'0027')
    assert set(inspect(engine).get_table_names()) == before
    engine.dispose()


def test_revoked_or_expired_devices_are_hidden_without_hiding_offline_devices(mcp_db):
    from task_center.entrypoints.mcp.models import AgentCredential
    ctx = mcp_db
    expired = register(ctx['token'])
    disconnected = register(client(ctx))
    offline = register(client(ctx))
    action(ctx, disconnected, 'disconnect')
    with ctx['factory']() as db:
        db.get(AgentCredential, expired['credential_id']).expires_at = timestamp(-10)
        db.get(Device, offline['id']).last_seen_at = timestamp(-300)
        db.commit()
        visible = devices(db,ctx['alice'])['devices']
        assert [row['id'] for row in visible] == [offline['id']]
        assert not visible[0]['online']
        assert db.get(Device, disconnected['id']) is not None


@pytest.mark.parametrize('redirect',[False,True])
def test_temporary_preflight_retries_only_on_original_device_until_redirect(mcp_db, redirect):
    ctx=mcp_db
    task=published_task(ctx)
    token, other, plugin=ctx['token'], client(ctx), client(ctx,dispatcher=True)
    first, second=register(token), register(other)
    args={'task_id':task['id'],'expected_version':task['version']}
    request=call(plugin,'request_run',**args,device_id=first['id'])
    pending=call(token,'report_preflight',task_id=task['id'],run_request_id=request['id'],
                 device_key=KEY,reason='WORKSPACE_DIRTY',retryable=True)
    assert pending['status']=='pending' and pending['expires_at']==request['expires_at']
    check_error('RUN_RESERVED',call,other,'claim_task',**args,device_key=KEY,run_request_id=request['id'])
    if redirect:
        new=call(plugin,'request_run',**args,device_id=second['id'])
        check_error('RUN_RESERVED',call,token,'claim_task',**args,device_key=KEY,run_request_id=request['id'])
        token, request=other,new
    assert call(token,'claim_task',**args,device_key=KEY,run_request_id=request['id'])['lease_id']
