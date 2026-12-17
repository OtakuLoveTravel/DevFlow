"""真实数据库校验 MCP 身份、幂等与租约；端到端协议另见 SDK 客户端测试。"""
from __future__ import annotations

import hashlib
import importlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


def test_mcp_transport_is_official_sdk_and_requires_authentication():
    from task_center.entrypoints.mcp.server import create_mcp_app, get_mcp_server
    server = get_mcp_server()
    assert server.name == '研发任务中心'
    app = create_mcp_app()
    assert callable(app)


def test_mcp_write_tools_require_explicit_unique_request():
    from task_center.entrypoints.mcp.service import validate_request_id
    from task_center.core.errors import AppError
    with pytest.raises(AppError) as error:
        validate_request_id('')
    assert error.value.code == 'VALIDATION_ERROR'
    assert validate_request_id('a-client-unique-id') == 'a-client-unique-id'


def test_mcp_tool_contract_exposes_only_supported_lifecycle_actions():
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    names = set(TOOL_SCHEMAS)
    assert {'list_my_tasks', 'create_task', 'claim_task', 'update_progress', 'submit_result'} <= names
    assert {'list_tasks','publish_task','edit_task','start_task','complete_task'} <= names
    assert not names.intersection({'accept_task', 'reassign_task', 'cancel_task','set_ai_execution'})
    assert TOOL_SCHEMAS['submit_result']['required'] == ['request_id', 'task_id', 'expected_version', 'lease_id', 'summary']


@pytest.fixture
def mcp_db(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from task_center.core import database
    import task_center.extended  # register persistent extension tables
    from task_center.core.security import Principal, hash_password
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.entrypoints.mcp.service import issue_credential
    from task_center.models import User, Team, TeamMember, Project, ProjectMember, ProjectTeam
    engine = create_engine(f'sqlite:///{tmp_path}/mcp.sqlite3', connect_args={'check_same_thread': False, 'timeout': 10})
    @event.listens_for(engine, 'connect')
    def settings(connection, _):
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('PRAGMA foreign_keys=ON')
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    database.Base.metadata.create_all(engine)
    admin = Principal('admin', 'admin', '管理员')
    alice = Principal('alice', 'member', '成员甲')
    with factory() as db:
        db.add_all([User(id='admin', email='admin@test.local', name='管理员', password_hash=hash_password('Admin123!'), role='admin'), User(id='alice', email='alice@test.local', name='成员甲', password_hash=hash_password('Member123!'), role='member'), User(id='bob', email='bob@test.local', name='成员乙', password_hash=hash_password('Member123!'), role='member')])
        db.flush()
        db.add_all([Team(id='team1', name='一队', manager_id='admin'), Team(id='team2', name='二队', manager_id='admin'), Project(id='p1', name='项目一'), Project(id='p2', name='项目二')])
        db.flush()
        db.add_all([TeamMember(team_id='team1', user_id='alice', role='member'), TeamMember(team_id='team2', user_id='bob', role='member'), ProjectMember(project_id='p1', user_id='admin', role='manager'), ProjectMember(project_id='p2', user_id='admin', role='manager'), ProjectMember(project_id='p1', user_id='alice', role='member'), ProjectMember(project_id='p2', user_id='bob', role='member'), ProjectTeam(project_id='p1', team_id='team1'), ProjectTeam(project_id='p2', team_id='team2')])
        db.commit()
        credential = issue_credential(db, admin, {'name': '测试执行Agent', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['tasks:read', 'tasks:create', 'tasks:claim', 'tasks:write', 'worklogs:write', 'files:read', 'files:write', 'results:submit', 'recommendations:read']})
    yield {'factory': factory, 'token': credential['token'], 'credential_id': credential['id'], 'admin': admin, 'alice': alice, 'tmp_path': tmp_path}
    engine.dispose()


def new_draft(context, title='MCP 新增任务', human_confirm=True, **overrides):
    from task_center.entrypoints.mcp.service import dispatch
    args = {'title': title, 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development', **overrides}
    created = dispatch(context['token'], 'create_task', {'request_id': f'create-{title}', 'task': args})['data']
    # Legacy execution tests explicitly arrange a HUMAN confirmation after Agent creation.
    # Unconfirmed/default behavior is covered separately with human_confirm=False.
    if human_confirm and overrides.get('execution_mode')!='remote' and overrides.get('fields',{}).get('agent_execution_allowed') is not False:
        from task_center.services import TaskService
        from task_center.models import Task
        with context['factory']() as db:
            service=TaskService(db,context['alice']);task=db.get(Task,created['id'])
            if not task.ai_execution_confirmed:
                return service.action(task.id,'set_ai_execution',{'expected_version':task.version,'ai_execution_confirmed':True,'ai_instructions':'依据测试任务要求修复指定业务模块，执行完整验证并提交可复核成果。'})
            return service.get_task(task.id)
    return created


def published_task(context, **overrides):
    from task_center.services import TaskService
    data = new_draft(context, **{'assignee_id': 'alice', 'acceptor_id': 'admin', 'acceptance_criteria': '测试通过并提交证据', 'deliverable': '提交修改成果及测试证据', 'due_date': '2026-12-31', **overrides})
    with context['factory']() as db:
        return TaskService(db, context['admin']).action(data['id'], 'publish', {'expected_version': data['version']})


def test_agent_create_is_durable_idempotent_and_does_not_publish(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    first = new_draft(mcp_db)
    replay = new_draft(mcp_db)
    assert first['id'] == replay['id']
    assert replay['status'] == 'draft'
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'create_task', {'request_id': 'create-MCP 新增任务', 'task': {'title': '不同内容', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'bug'}})
    assert error.value.code == 'IDEMPOTENCY_KEY_REUSED'


def test_agent_cannot_read_cross_project_or_write_supervisor_status(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    from task_center.services import TaskService
    with mcp_db['factory']() as db:
        other = TaskService(db, mcp_db['admin']).create_task({'title': '不可见', 'project_id': 'p2', 'owner_team_id': 'team2', 'type': 'development'})
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_task', {'task_id': other['id']})
    assert error.value.code == 'NOT_FOUND'
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'change_task_status', {'request_id': 'bad-state', 'task_id': other['id'], 'expected_version': 1, 'lease_id': 'x', 'target_status': 'accepted'})
    assert error.value.code == 'VALIDATION_ERROR'


def test_claim_progress_work_and_submit_round_trip(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    task = published_task(mcp_db)
    token = mcp_db['token']
    claim = dispatch(token, 'claim_task', {'request_id': 'claim', 'task_id': task['id'], 'expected_version': task['version']})['data']
    assert claim['status'] == 'in_progress'
    progress = dispatch(token, 'update_progress', {'request_id': 'progress', 'task_id': task['id'], 'expected_version': claim['version'], 'lease_id': claim['lease_id'], 'progress': 60, 'note': '开发完成，正在测试'})['data']
    work = dispatch(token, 'log_work', {'request_id': 'work', 'task_id': task['id'], 'lease_id': claim['lease_id'], 'work_date': '2026-12-11', 'minutes': 60})['data']
    submitted = {'request_id': 'submit', 'task_id': task['id'], 'expected_version': progress['version'], 'lease_id': claim['lease_id'], 'summary': '已完成，测试通过', 'worklog_ids': [work['id']], 'test_evidence': '本地测试全部通过'}
    result = dispatch(token, 'submit_result', submitted)
    assert result['data']['status'] == 'pending_review'
    assert dispatch(token, 'submit_result', submitted) == result
    details = dispatch(token, 'get_task', {'task_id': task['id']})['data']
    assert details['status'] == 'pending_review'


def test_concurrent_claim_only_one_succeeds(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    task = published_task(mcp_db)
    def claim(index):
        try:
            dispatch(mcp_db['token'], 'claim_task', {'request_id': f'claim-{index}', 'task_id': task['id'], 'expected_version': task['version']})
            return 'success'
        except AppError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, range(2)))
    assert results.count('success') == 1
    assert set(results) <= {'success', 'VERSION_CONFLICT', 'LEASE_CONFLICT'}


def test_lease_expiry_and_credential_revocation_are_immediate(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.entrypoints.mcp.models import TaskLease, AgentCredential
    from task_center.core.errors import AppError
    task = published_task(mcp_db)
    claim = dispatch(mcp_db['token'], 'claim_task', {'request_id': 'claim', 'task_id': task['id'], 'expected_version': task['version']})['data']
    with mcp_db['factory']() as db:
        db.get(TaskLease, claim['lease_id']).expires_at = '2000-01-01T00:00:00+00:00'
        db.commit()
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'log_work', {'request_id': 'late', 'task_id': task['id'], 'lease_id': claim['lease_id'], 'work_date': '2026-12-11', 'minutes': 60})
    assert error.value.code == 'LEASE_EXPIRED'
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).active = False
        db.commit()
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})
    assert error.value.code == 'UNAUTHENTICATED'


def test_rollback_batch_creation_leaves_no_partial_drafts(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    from task_center.models import Task
    from sqlalchemy import select
    with pytest.raises(AppError):
        dispatch(mcp_db['token'], 'draft_tasks', {'request_id': 'batch', 'project_id': 'p1', 'drafts': [{'client_item_id': 'a', 'title': '应回滚的首条', 'owner_team_id': 'team1', 'type': 'development'}, {'client_item_id': 'b', 'title': '错误团队', 'owner_team_id': 'team2', 'type': 'bug'}]})
    with mcp_db['factory']() as db:
        assert not db.scalars(select(Task).where(Task.title == '应回滚的首条')).all()


@pytest.mark.asyncio
@pytest.mark.parametrize('protocol', ['modern', 'legacy'])
async def test_official_sdk_client_lists_and_creates_tasks(mcp_db, protocol):
    import httpx2
    from contextlib import asynccontextmanager
    from fastapi import FastAPI
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from task_center.entrypoints.mcp.server import create_mcp_app
    mcp_app = create_mcp_app()
    app = FastAPI()
    app.mount('/mcp', mcp_app)
    async with mcp_app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={'Authorization': f"Bearer {mcp_db['token']}"}, follow_redirects=True) as http:
            async with streamable_http_client('http://testserver/mcp/', http_client=http) as streams:
                async with ClientSession(*streams) as client:
                    discovery = await (client.discover() if protocol == 'modern' else client.initialize())
                    assert client.protocol_version == ('2026-07-28' if protocol == 'modern' else '2025-11-25')
                    tools = await client.list_tools()
                    assert 'submit_result' in {tool.name for tool in tools.tools}
                    workbench = next(t for t in tools.tools if t.name == 'list_my_tasks')
                    uri = workbench.meta['ui']['resourceUri']
                    assert uri == 'ui://devflow/workbench/v1/drafts'
                    resources = await client.list_resources()
                    assert [r.uri for r in resources.resources] == [uri]
                    ui = (await client.read_resource(uri)).contents[0]
                    assert ui.mime_type == 'text/html;profile=mcp-app'
                    assert 'ui/initialize' in ui.text and 'CAN_CREATE' not in ui.text
                    assert mcp_db['token'] not in ui.text
                    result = await client.call_tool('create_task', {'request_id': 'sdk-create', 'task': {'title': '真实 MCP SDK 草稿', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development'}})
                    assert result.is_error is False
                    assert result.structured_content['data']['status'] == 'draft'
                    failure = await client.call_tool('get_task', {'task_id': 'missing-or-unauthorized'})
                    assert failure.is_error is True
                    assert failure.structured_content['code'] == 'NOT_FOUND'
                    assert failure.structured_content['retryable'] is False


def test_unshared_source_text_and_file_index_are_not_disclosed(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    from task_center.models import File
    task = new_draft(mcp_db)
    with mcp_db['factory']() as db:
        db.add(File(id='private-source', task_id=task['id'], kind='source', filename='secret.txt', storage_key='secret-random', sha256='x', size=10, content_type='text/plain', shared=False, sensitive=True, created_by='admin', text='保密的原始来源', parse_status='ready', ready=True))
        db.commit()
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_file_text', {'file_id': 'private-source'})
    assert error.value.code == 'NOT_FOUND'
    result = dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})
    assert not result['data']['files']


def test_agent_cannot_see_others_task_even_in_same_project(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    from task_center.services import TaskService
    with mcp_db['factory']() as db:
        task = TaskService(db, mcp_db['admin']).create_task({'title': '他人草稿', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development'})
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})
    assert error.value.code == 'NOT_FOUND'


@pytest.mark.asyncio
async def test_mcp_rejects_missing_bearer_even_for_discovery(mcp_db):
    import httpx2
    from task_center.entrypoints.mcp.server import create_mcp_app
    app = create_mcp_app()
    async with app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http:
            response = await http.post('http://testserver/', json={'jsonrpc': '2.0', 'id': 1, 'method': 'server/discover'})
            assert response.status_code == 401
            assert response.json()['code'] == 'UNAUTHENTICATED'


def test_schema_rejects_unknown_parameters_and_invalid_progress(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    for args in ({'request_id': 'a', 'task_id': 'x', 'expected_version': 1, 'lease_id': 'x', 'progress': 101}, {'request_id': 'a', 'task_id': 'x', 'expected_version': 1, 'lease_id': 'x', 'progress': 50, 'assignee_id': 'bob'}):
        with pytest.raises(AppError) as error:
            dispatch(mcp_db['token'], 'update_progress', args)
        assert error.value.code == 'VALIDATION_ERROR'


def test_scope_restriction_is_enforced_before_read_or_replay(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.core.errors import AppError
    task = new_draft(mcp_db)
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).scopes = ['tasks:create']
        db.commit()
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})
    assert error.value.code == 'FORBIDDEN'


@pytest.mark.asyncio
async def test_mcp_rejects_untrusted_origin(mcp_db):
    import httpx2
    from task_center.entrypoints.mcp.server import create_mcp_app
    app = create_mcp_app()
    async with app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={'Authorization': f"Bearer {mcp_db['token']}", 'Origin': 'https://untrusted.example'}) as http:
            response = await http.post('http://testserver/', json={'jsonrpc': '2.0', 'id': 1, 'method': 'server/discover'})
            assert response.status_code == 403


def test_project_membership_removal_revokes_lists_and_create_replay(mcp_db):
    from sqlalchemy import delete
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import ProjectMember
    from task_center.core.errors import AppError
    new_draft(mcp_db)
    with mcp_db['factory']() as db:
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == 'alice', ProjectMember.project_id == 'p1'))
        db.commit()
    listed = dispatch(mcp_db['token'], 'list_projects', {})
    assert listed['data']['items'] == []
    with pytest.raises(AppError) as error:
        new_draft(mcp_db)
    assert error.value.code in ('FORBIDDEN', 'NOT_FOUND')


def test_project_listing_ignores_legacy_orphan_customer_link(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import Customer, ProjectCustomer
    with mcp_db['factory']() as db:
        db.connection().exec_driver_sql('PRAGMA foreign_keys=OFF')
        db.add(Customer(id='c1', name='正常客户'))
        db.flush()
        db.add_all([ProjectCustomer(project_id='p1', customer_id='c1'),
                    ProjectCustomer(project_id='p1', customer_id='missing')])
        try:
            db.commit()
        finally:
            db.connection().exec_driver_sql('PRAGMA foreign_keys=ON')
    items = dispatch(mcp_db['token'], 'list_projects', {})['data']['items']
    assert [item['id'] for item in items] == ['p1']
    assert [link['customer_name'] for link in items[0]['customer_links']] == ['正常客户']


@pytest.mark.asyncio
async def test_read_transport_internal_error_has_correlatable_request_id(monkeypatch, caplog):
    from types import SimpleNamespace
    from task_center.entrypoints.mcp import server

    def fail(*_):
        raise RuntimeError('synthetic fault')

    monkeypatch.setattr(server, 'dispatch', fail)
    result = await server._call_tool(SimpleNamespace(request=None),
                                     SimpleNamespace(name='list_projects', arguments={}))
    body = result.structured_content
    assert result.is_error and body['code'] == 'INTERNAL_ERROR'
    assert body['request_id'] == body['incident_id']
    assert len(body['request_id']) == 32
    assert body['request_id'] in caplog.text and body['request_id'] in body['message']
    assert 'synthetic fault' not in body['message']


def test_individual_source_grant_is_separate_from_member_sharing(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import File
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        db.add(File(id='standalone-source', kind='source', filename='requirements.txt', storage_key='source-key', sha256='a', size=30, content_type='text/plain', shared=False, sensitive=True, created_by='admin', text='独立授权给计划 Agent 的需求来源', parse_status='ready', ready=True))
        db.commit()
        extra = issue_credential(db, mcp_db['admin'], {'name': '计划 Agent', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['files:read', 'tasks:create'], 'source_file_ids': ['standalone-source']})
    result = dispatch(extra['token'], 'get_file_text', {'file_id': 'standalone-source'})
    assert result['data']['text'] == '独立授权给计划 Agent 的需求来源'
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_file_text', {'file_id': 'standalone-source'})
    assert error.value.code == 'NOT_FOUND'
    with mcp_db['factory']() as db:
        assert db.get(File, 'standalone-source').shared is False


def test_lease_renewal_and_release_require_current_lease_version(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    task = published_task(mcp_db)
    claim = dispatch(mcp_db['token'], 'claim_task', {'request_id': 'claim', 'task_id': task['id'], 'expected_version': task['version']})['data']
    args = {'request_id': 'renew', 'task_id': task['id'], 'lease_id': claim['lease_id'], 'lease_version': claim['lease_version'], 'lease_seconds': 1200}
    renewed = dispatch(mcp_db['token'], 'renew_claim', args)
    assert renewed['data']['lease_version'] == 2
    assert dispatch(mcp_db['token'], 'renew_claim', args) == renewed
    current = dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})['data']
    assert current['execution_lease']['lease_version'] == 2
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'release_claim', {'request_id': 'stale-release', 'task_id': task['id'], 'lease_id': claim['lease_id'], 'lease_version': 1})
    assert error.value.code == 'VERSION_CONFLICT'
    released = dispatch(mcp_db['token'], 'release_claim', {'request_id': 'release', 'task_id': task['id'], 'lease_id': claim['lease_id'], 'lease_version': 2})
    assert released['data']['active'] is False
    current = dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})['data']
    assert current['status'] == 'in_progress'
    assert current['execution_lease'] is None


@pytest.mark.asyncio
async def test_controlled_upload_checksum_download_and_required_delivery(mcp_db, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from starlette.responses import JSONResponse
    from task_center.core import database
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.api import router
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import File
    from sqlalchemy import func, select
    from task_center import files as core_files
    file_root = mcp_db['tmp_path'] / 'data'
    for directory in ['files', 'tmp', 'db', 'snapshots', 'backups']:
        (file_root / directory).mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(database, 'DATA_DIR', file_root)
    if hasattr(core_files, 'DATA_DIR'):
        monkeypatch.setattr(core_files, 'DATA_DIR', file_root)
    task = published_task(mcp_db, require_file=True)
    token = mcp_db['token']
    claimed = dispatch(token, 'claim_task', {'request_id': 'claim', 'task_id': task['id'], 'expected_version': task['version']})['data']
    submit_args = {'request_id': 'submit-missing', 'task_id': task['id'], 'lease_id': claimed['lease_id'], 'expected_version': claimed['version'], 'summary': '完成文件任务'}
    with pytest.raises(AppError) as missing:
        dispatch(token, 'submit_result', submit_args)
    assert missing.value.code == 'REQUIRED_FILE_MISSING'
    content = '测试证据：全部验证通过。'.encode()
    prepared = dispatch(token, 'prepare_upload', {'request_id': 'prepare', 'task_id': task['id'], 'lease_id': claimed['lease_id'], 'filename': 'evidence.txt', 'size': len(content), 'sha256': hashlib.sha256(content).hexdigest(), 'content_type': 'text/plain'})['data']
    app = FastAPI()
    app.include_router(router)
    @app.exception_handler(AppError)
    async def app_error(request, error):
        return JSONResponse({'code': error.code, 'message': error.message}, status_code=error.status)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver', headers={'Authorization': f'Bearer {token}'}) as client:
        rejected = await client.put(prepared['upload_url'], content=b'x' * len(content))
        assert rejected.status_code == 400
        assert rejected.json()['code'] == 'FILE_REJECTED'
        uploaded = await client.put(prepared['upload_url'], content=content)
        assert uploaded.status_code == 200, uploaded.text
        repeated = await client.put(prepared['upload_url'], content=content)
        assert repeated.status_code == 200
        completed = dispatch(token, 'complete_upload', {'request_id': 'complete', 'upload_id': prepared['upload_id'], 'lease_id': claimed['lease_id']})['data']
        downloaded = await client.get(f"/api/v1/agent/files/{completed['file_id']}/download")
        assert downloaded.status_code == 200
        assert downloaded.content == content
    with mcp_db['factory']() as db:
        assert db.scalar(select(func.count()).select_from(File).where(File.task_id == task['id'])) == 1
    submitted = dispatch(token, 'submit_result', {**submit_args, 'request_id': 'submit-ready', 'file_ids': [completed['file_id']]})['data']
    assert submitted['status'] == 'pending_review'
    assert submitted['delivery_id']
    assert submitted['delivery_version'] == 1


def test_token_rotation_preserves_identity_and_idempotency_history(mcp_db):
    from task_center.entrypoints.mcp.api import rotate_credential
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    original = new_draft(mcp_db)
    with mcp_db['factory']() as db:
        changed = rotate_credential(mcp_db['credential_id'], {}, db, mcp_db['admin'])
    with pytest.raises(AppError) as error:
        dispatch(mcp_db['token'], 'get_task', {'task_id': original['id']})
    assert error.value.code == 'UNAUTHENTICATED'
    assert changed['id'] == mcp_db['credential_id']
    mcp_db['token'] = changed['token']
    replay = new_draft(mcp_db)
    assert replay['id'] == original['id']


def test_reassignment_invalidates_old_lease_and_requires_new_executor_confirmation(mcp_db):
    from sqlalchemy import select
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.core.errors import AppError
    from task_center.models import ProjectMember
    from task_center.services import TaskService
    task = published_task(mcp_db)
    claimed = dispatch(mcp_db['token'], 'claim_task', {'request_id': 'claim-a', 'task_id': task['id'], 'expected_version': task['version']})['data']
    with mcp_db['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        reassigned = TaskService(db, mcp_db['admin']).action(task['id'], 'reassign', {'expected_version': claimed['version'], 'assignee_id': 'bob', 'reason': '调整责任'})
        bob = issue_credential(db, mcp_db['admin'], {'name': '乙执行 Agent', 'user_id': 'bob', 'project_ids': ['p1'], 'scopes': ['tasks:read', 'tasks:claim', 'tasks:write']})
    with pytest.raises(AppError) as denied:
        dispatch(mcp_db['token'], 'update_progress', {'request_id': 'old-owner-write', 'task_id': task['id'], 'expected_version': reassigned['version'], 'lease_id': claimed['lease_id'], 'progress': 20})
    assert denied.value.code in ('NOT_FOUND', 'LEASE_EXPIRED')
    with pytest.raises(AppError) as denied:
        dispatch(bob['token'], 'claim_task', {'request_id':'before-confirm','task_id':task['id'],'expected_version':reassigned['version']})
    assert denied.value.status == 404
    from task_center.core.security import Principal
    with mcp_db['factory']() as db:
        reassigned = TaskService(db, Principal('bob','member','乙')).action(task['id'],'set_ai_execution',{
            'expected_version':reassigned['version'],'ai_execution_confirmed':True,'ai_instructions':'乙本人确认后领取'})
    claim_b = dispatch(bob['token'], 'claim_task', {'request_id': 'claim-b', 'task_id': task['id'], 'expected_version': reassigned['version']})['data']
    assert claim_b['lease_id'] != claimed['lease_id']


def test_manager_cannot_delegate_another_member_using_readonly_project_membership(mcp_db):
    from task_center.core.security import Principal
    from task_center.entrypoints.mcp.service import issue_credential
    from task_center.models import User
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        db.get(User, 'alice').role = 'manager'
        db.commit()
        with pytest.raises(AppError) as denied:
            issue_credential(db, Principal('alice', 'manager', '只读主管'), {'name': '越权代表管理员', 'user_id': 'admin', 'project_ids': ['p1'], 'scopes': ['tasks:read']})
    assert denied.value.code == 'FORBIDDEN'


def test_task_type_grant_narrowing_blocks_old_create_replay(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.core.errors import AppError
    new_draft(mcp_db)
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).task_types = ['bug']
        db.commit()
    with pytest.raises(AppError) as denied:
        new_draft(mcp_db)
    assert denied.value.code == 'FORBIDDEN'
    task = new_draft(mcp_db, title='类型受限的缺陷', type='bug')
    with pytest.raises(AppError) as denied:
        dispatch(mcp_db['token'], 'update_task', {'request_id': 'change-type', 'task_id': task['id'], 'expected_version': task['version'], 'patch': {'type': 'development'}})
    assert denied.value.code == 'FORBIDDEN'


def test_linked_template_is_indexed_and_readable_without_direct_task_id(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import File, TaskFile
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        db.add(File(id='linked-template', task_id=None, kind='template', filename='template.txt', storage_key='template-key', sha256='x', size=10, content_type='text/plain', shared=True, created_by='admin', text='已固定的模板版本', parse_status='parsed', ready=True))
        db.flush()
        db.add(TaskFile(task_id=task['id'], file_id='linked-template', shared=False))
        db.commit()
    result = dispatch(mcp_db['token'], 'get_task', {'task_id': task['id']})['data']
    assert 'linked-template' in {file['id'] for file in result['files']}
    text = dispatch(mcp_db['token'], 'get_file_text', {'file_id': 'linked-template'})['data']
    assert text['text'] == '已固定的模板版本'


def test_source_grant_cannot_bypass_a_link_to_an_out_of_scope_project(mcp_db):
    from task_center.entrypoints.mcp.service import issue_credential
    from task_center.models import File, TaskFile
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        outside = TaskService(db, mcp_db['admin']).create_task({'title': '项目二的来源', 'project_id': 'p2', 'owner_team_id': 'team2', 'type': 'requirement'})
        db.add(File(id='outside-linked-source', task_id=None, kind='source', filename='source.txt', storage_key='source-key', sha256='x', size=10, content_type='text/plain', shared=False, created_by='admin', text='项目二材料', parse_status='parsed', ready=True))
        db.flush()
        db.add(TaskFile(task_id=outside['id'], file_id='outside-linked-source', shared=False))
        db.commit()
        with pytest.raises(AppError) as denied:
            issue_credential(db, mcp_db['admin'], {'name': '禁止跨项目来源', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['files:read'], 'source_file_ids': ['outside-linked-source']})
    assert denied.value.code == 'FORBIDDEN'


def test_agent_draft_can_link_only_its_authorized_sources_and_templates(mcp_db):
    from sqlalchemy import select
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import File, TaskFile
    existing = published_task(mcp_db)
    with mcp_db['factory']() as db:
        db.add_all([File(id='grant-source', kind='source', filename='private.txt', storage_key='source-link-key', sha256='x', size=10, content_type='text/plain', shared=False, created_by='admin', text='授权来源', parse_status='parsed', ready=True), File(id='reuse-template', kind='template', filename='template.txt', storage_key='template-link-key', sha256='y', size=10, content_type='text/plain', shared=True, created_by='admin', text='模板', parse_status='parsed', ready=True)])
        db.flush(); db.add(TaskFile(task_id=existing['id'], file_id='reuse-template', shared=False)); db.commit()
        granted = issue_credential(db, mcp_db['admin'], {'name': '有来源的规划Agent', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['tasks:create', 'tasks:read', 'files:read'], 'source_file_ids': ['grant-source']})
    args = {'request_id': 'linked-draft', 'task': {'title': '引用授权文件起草', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'document', 'source_file_ids': ['grant-source'], 'template_file_ids': ['reuse-template']}}
    draft = dispatch(granted['token'], 'create_task', args)['data']
    assert draft['source_file_ids'] == ['grant-source']
    assert draft['template_file_ids'] == ['reuse-template']
    with mcp_db['factory']() as db:
        assert db.get(File, 'grant-source').shared is False
        link = db.scalar(select(TaskFile).where(TaskFile.task_id == draft['id'], TaskFile.file_id == 'grant-source'))
        assert link.shared is False
    from task_center.core.errors import AppError
    with pytest.raises(AppError) as denied:
        dispatch(mcp_db['token'], 'create_task', {**args, 'request_id': 'no-source-grant'})
    assert denied.value.code in ('NOT_FOUND', 'FORBIDDEN')


def test_explicit_source_grant_is_rechecked_after_file_links_change_project(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import File, TaskFile
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        db.add(File(id='source-moved', kind='source', filename='source.txt', storage_key='moved-key', sha256='x', size=10, content_type='text/plain', shared=False, created_by='admin', text='来源', parse_status='parsed', ready=True)); db.commit()
        grant = issue_credential(db, mcp_db['admin'], {'name': '来源范围重检', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['files:read'], 'source_file_ids': ['source-moved']})
        outside = TaskService(db, mcp_db['admin']).create_task({'title': '后来绑定其他项目', 'project_id': 'p2', 'owner_team_id': 'team2', 'type': 'requirement'})
        db.add(TaskFile(task_id=outside['id'], file_id='source-moved', shared=False)); db.commit()
    with pytest.raises(AppError) as denied:
        dispatch(grant['token'], 'get_file_text', {'file_id': 'source-moved'})
    assert denied.value.code == 'NOT_FOUND'


def test_batch_drafts_link_granted_source_once_per_task_and_replay(mcp_db):
    from sqlalchemy import select, func
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import File, TaskFile
    with mcp_db['factory']() as db:
        db.add(File(id='batch-source', kind='source', filename='requirements.txt', storage_key='batch-source-key', sha256='x', size=10, content_type='text/plain', shared=False, created_by='admin', text='批量需求', parse_status='parsed', ready=True)); db.commit()
        granted = issue_credential(db, mcp_db['admin'], {'name': '批量来源草稿', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['tasks:create', 'files:read'], 'source_file_ids': ['batch-source']})
    args = {'request_id': 'batch-links', 'project_id': 'p1', 'drafts': [{'client_item_id': str(index), 'title': f'来源任务{index}', 'owner_team_id': 'team1', 'type': 'requirement', 'source_file_ids': ['batch-source']} for index in range(2)]}
    result = dispatch(granted['token'], 'draft_tasks', args)
    assert len(result['data']['items']) == 2
    assert dispatch(granted['token'], 'draft_tasks', args) == result
    with mcp_db['factory']() as db:
        assert db.scalar(select(func.count()).select_from(TaskFile).where(TaskFile.file_id == 'batch-source')) == 2
        assert not any(link.shared for link in db.scalars(select(TaskFile).where(TaskFile.file_id == 'batch-source')))


def test_file_sharing_and_task_type_grant_must_match_same_link(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.models import File, TaskFile
    from task_center.core.errors import AppError
    allowed = published_task(mcp_db, title='允许类型A', type='requirement')
    disallowed = published_task(mcp_db, title='禁止类型B', type='bug')
    with mcp_db['factory']() as db:
        db.add(File(id='mixed-sharing-source', kind='source', filename='mixed.txt', storage_key='mixed-sharing-key', sha256='x', size=10, content_type='text/plain', shared=False, created_by='admin', text='类型B的分享不得借给类型A', parse_status='parsed', ready=True)); db.flush()
        db.add_all([TaskFile(task_id=allowed['id'], file_id='mixed-sharing-source', shared=False), TaskFile(task_id=disallowed['id'], file_id='mixed-sharing-source', shared=True)]); db.commit()
        credential = issue_credential(db, mcp_db['admin'], {'name': '只准类型A', 'user_id': 'alice', 'project_ids': ['p1'], 'task_types': ['requirement'], 'scopes': ['tasks:read', 'files:read']})
    with pytest.raises(AppError) as denied:
        dispatch(credential['token'], 'get_file_text', {'file_id': 'mixed-sharing-source'})
    assert denied.value.code == 'NOT_FOUND'
    task = dispatch(credential['token'], 'get_task', {'task_id': allowed['id']})['data']
    assert 'mixed-sharing-source' not in {item['id'] for item in task['files']}
    with mcp_db['factory']() as db:
        explicit = issue_credential(db, mcp_db['admin'], {'name': '类型A显式原件授权', 'user_id': 'alice', 'project_ids': ['p1'], 'task_types': ['requirement'], 'scopes': ['tasks:read', 'files:read'], 'source_file_ids': ['mixed-sharing-source']})
    assert dispatch(explicit['token'], 'get_file_text', {'file_id': 'mixed-sharing-source'})['data']['text'] == '类型B的分享不得借给类型A'


def test_change_status_confirms_claim_started_task_without_side_effects(mcp_db):
    from sqlalchemy import select, func
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import TaskEvent
    from task_center.core.errors import AppError
    task = published_task(mcp_db)
    claim = dispatch(mcp_db['token'], 'claim_task', {'request_id': 'claim-status', 'task_id': task['id'], 'expected_version': task['version']})['data']
    with mcp_db['factory']() as db:
        before = db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == task['id']))
    args = {'request_id': 'confirm-status', 'task_id': task['id'], 'expected_version': claim['version'], 'lease_id': claim['lease_id'], 'target_status': 'in_progress'}
    confirmed = dispatch(mcp_db['token'], 'change_task_status', args)
    assert confirmed['data']['status'] == 'in_progress'
    assert confirmed['data']['version'] == claim['version']
    assert dispatch(mcp_db['token'], 'change_task_status', args) == confirmed
    assert dispatch(mcp_db['token'], 'change_task_status', {**args, 'request_id': 'confirm-again'})['data']['version'] == claim['version']
    with mcp_db['factory']() as db:
        after = db.scalar(select(func.count()).select_from(TaskEvent).where(TaskEvent.task_id == task['id']))
    assert before == after
    with pytest.raises(AppError) as denied:
        dispatch(mcp_db['token'], 'change_task_status', {**args, 'request_id': 'stale-confirm', 'expected_version': task['version']})
    assert denied.value.code == 'VERSION_CONFLICT'


def test_mcp_draft_contract_accepts_explicit_deliverable(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    draft = dispatch(mcp_db['token'], 'create_task', {'request_id': 'deliverable-draft', 'task': {'title': '明确交付物', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'document', 'deliverable': '提交包含测试证据的报告'}})['data']
    assert draft['deliverable'] == '提交包含测试证据的报告'


def test_human_task_edit_locks_draft_against_mcp_and_keeps_cross_entry_revisions(mcp_db):
    from sqlalchemy import select
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from task_center.integrations.records import Conversation, DraftMeta, DraftRevision
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        draft = TaskService(db, mcp_db['admin']).create_task({'title': '模型建议标题', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development'})
        conversation = Conversation(owner_id='admin', project_id='p1', owner_team_id='team1'); db.add(conversation); db.flush()
        meta = DraftMeta(task_id=draft['id'], conversation_id=conversation.id, source_key='cross-entry-source', locked_fields=[]); db.add(meta); db.commit()
        changed = TaskService(db, mcp_db['admin']).update_task(draft['id'], {'expected_version': draft['version'], 'title': '人工确认标题'})
        db.refresh(meta)
        assert 'title' in meta.locked_fields
        assert db.scalar(select(DraftRevision).where(DraftRevision.task_id == draft['id'], DraftRevision.version == changed['version'], DraftRevision.source == 'human')) is not None
        changed=TaskService(db,mcp_db['admin']).action(draft['id'],'set_ai_execution',{'expected_version':changed['version'],'ai_execution_confirmed':True,'ai_instructions':'按人工确认的标题处理，严格限定修改范围并提交验证证据。'})
        credential = issue_credential(db, mcp_db['admin'], {'name': '同主管的MCP', 'user_id': 'admin', 'project_ids': ['p1'], 'scopes': ['tasks:read', 'tasks:create', 'tasks:write']})
    with pytest.raises(AppError) as denied:
        dispatch(credential['token'], 'update_task', {'request_id': 'overwrite-human-title', 'task_id': draft['id'], 'expected_version': changed['version'], 'patch': {'title': 'Agent覆盖人工标题'}})
    assert denied.value.code == 'FIELD_LOCKED'
    with pytest.raises(AppError) as denied_scope:
        dispatch(credential['token'], 'update_task', {'request_id':'fill-unlocked-description','task_id':draft['id'],'expected_version':changed['version'],'patch':{'description':'不能在确认后改写执行范围'}})
    assert denied_scope.value.code=='FORBIDDEN'
    with mcp_db['factory']() as db:
        assert db.scalar(select(DraftRevision).where(DraftRevision.task_id==draft['id'],DraftRevision.source=='agent')) is None



@pytest.mark.asyncio
@pytest.mark.parametrize('protocol', ['modern', 'legacy'])
async def test_official_sdk_change_status_succeeds_after_automatic_claim_start(mcp_db, protocol):
    import httpx2
    from fastapi import FastAPI
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from task_center.entrypoints.mcp.server import create_mcp_app
    task = published_task(mcp_db, title='SDK显式状态确认')
    mcp_app = create_mcp_app(); app = FastAPI(); app.mount('/mcp', mcp_app)
    async with mcp_app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), headers={'Authorization': f"Bearer {mcp_db['token']}"}, follow_redirects=True) as http:
            async with streamable_http_client('http://testserver/mcp/', http_client=http) as streams:
                async with ClientSession(*streams) as client:
                    await (client.discover() if protocol == 'modern' else client.initialize())
                    claimed = await client.call_tool('claim_task', {'request_id': 'sdk-status-claim', 'task_id': task['id'], 'expected_version': task['version']})
                    assert not claimed.is_error
                    claim = claimed.structured_content['data']
                    confirmed = await client.call_tool('change_task_status', {'request_id': 'sdk-status-confirm', 'task_id': task['id'], 'expected_version': claim['version'], 'lease_id': claim['lease_id'], 'target_status': 'in_progress'})
                    assert not confirmed.is_error
                    assert confirmed.structured_content['data']['status'] == 'in_progress'
                    assert confirmed.structured_content['data']['version'] == claim['version']


def test_change_status_starts_todo_task_with_preexisting_valid_lease(mcp_db):
    from datetime import datetime, timedelta, timezone
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.entrypoints.mcp.service import dispatch
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        lease = TaskLease(id='preexisting-todo-lease', task_id=task['id'], credential_id=mcp_db['credential_id'], assignee_id='alice', active=True, expires_at=(datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
        db.add(lease); db.commit()
    started = dispatch(mcp_db['token'], 'change_task_status', {'request_id': 'explicit-todo-start', 'task_id': task['id'], 'expected_version': task['version'], 'lease_id': lease.id, 'target_status': 'in_progress'})['data']
    assert started['status'] == 'in_progress'
    assert started['version'] == task['version'] + 1


def test_mcp_recommendation_selection_keeps_recommendation_audit(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.services import TaskService
    candidates = dispatch(mcp_db['token'], 'recommend_assignees', {'project_id': 'p1', 'skills': []})['data']
    assert candidates
    recommendation_id = candidates[0]['recommendation_id']
    draft = dispatch(mcp_db['token'], 'create_task', {'request_id': 'recommended-draft', 'task': {'title': '带推荐依据的草稿', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development', 'assignee_id': 'alice', 'recommendation_id': recommendation_id}})['data']
    assert draft['recommendation_id'] == recommendation_id
    with mcp_db['factory']() as db:
        TaskService(db,mcp_db['alice']).action(draft['id'],'set_ai_execution',{'expected_version':draft['version'],'ai_execution_confirmed':True,'ai_instructions':'按推荐任务范围实施，运行测试并提交完整验证记录。'})
    events = dispatch(mcp_db['token'], 'list_task_events', {'task_id': draft['id']})['data']['items']
    chosen = next(event for event in events if event['action'] == 'recommendation_selection')
    assert chosen['details']['recommendation_id'] == recommendation_id
    assert chosen['details']['selected_user_id'] == 'alice'

def test_customer_context_and_pause_revoke_agent_lease(mcp_db):
    from task_center.models import Customer,ProjectCustomer,Task,User
    from task_center.workspace import WorkspaceService
    from task_center.core.security import principal_for_user
    from task_center.services import TaskService
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError
    with mcp_db['factory']() as db:
        db.add(Customer(id='customer',name='客户'));db.flush();db.add(ProjectCustomer(project_id='p1',customer_id='customer',git_branch='customer/test'));db.commit()
        WorkspaceService(db,principal_for_user(db.get(User,'alice'))).save({'project_id':'p1','customer_id':'customer','local_directory':'~/work'})
    t=published_task(mcp_db,customer_id='customer')
    rows=dispatch(mcp_db['token'],'list_my_tasks',{'customer_id':'customer'})['data']
    assert t['id'] in str(rows)
    detail=dispatch(mcp_db['token'],'get_task',{'task_id':t['id']})['data']
    assert detail['execution_context']['git_branch']=='customer/test'
    assert detail['execution_context']['local_directory']=='~/work'
    claimed=dispatch(mcp_db['token'],'claim_task',{'request_id':'claim-customer','task_id':t['id'],'expected_version':t['version']})['data']
    with mcp_db['factory']() as db:
        obj=db.get(Task,t['id']);s=TaskService(db,mcp_db['admin'])
        paused=s.action(t['id'],'pause',{'expected_version':obj.version})
        resumed=s.action(t['id'],'resume',{'expected_version':paused['version']})
    with pytest.raises(AppError) as err:
        dispatch(mcp_db['token'],'update_progress',{'request_id':'stale-paused-lease','task_id':t['id'],'expected_version':resumed['version'],'lease_id':claimed['lease_id'],'progress':20})
    assert err.value.code=='LEASE_EXPIRED'

def test_remote_revokes_agent_lease_and_blocks_cached_replay(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.services import TaskService
    from task_center.models import Task
    from task_center.core.errors import AppError
    task=published_task(mcp_db)
    args={'request_id':'remote-claim','task_id':task['id'],'expected_version':task['version']}
    claimed=dispatch(mcp_db['token'],'claim_task',args)['data']
    with mcp_db['factory']() as db:
        row=db.get(Task,task['id'])
        TaskService(db,mcp_db['admin']).action(row.id,'set_execution_mode',{'expected_version':row.version,'execution_mode':'remote'})
    for name,payload in [('claim_task',args),('renew_claim',{'request_id':'remote-renew','task_id':task['id'],'lease_id':claimed['lease_id'],'lease_version':claimed['lease_version']}),('update_progress',{'request_id':'remote-progress','task_id':task['id'],'lease_id':claimed['lease_id'],'expected_version':claimed['version'],'progress':10})]:
        with pytest.raises(AppError) as err:dispatch(mcp_db['token'],name,payload)
        assert err.value.code=='NOT_FOUND'
    with pytest.raises(AppError) as hidden:dispatch(mcp_db['token'],'get_task',{'task_id':task['id']})
    assert hidden.value.code=='NOT_FOUND'
    with mcp_db['factory']() as db:
        result=TaskService(db,mcp_db['admin']).get_task(task['id'])
        assert result['execution_mode']=='remote' and result['ai_execution_confirmed'] is False


def test_mcp_precise_worklog_optional_minutes_preserves_idempotency(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.effort import effective_worklogs
    task=published_task(mcp_db)
    claim=dispatch(mcp_db['token'],'claim_task',{'request_id':'interval-claim','task_id':task['id'],'expected_version':task['version']})['data']
    args={'request_id':'interval-work','task_id':task['id'],'lease_id':claim['lease_id'],'work_date':'2026-12-07','started_at':'2026-12-07T23:00:00+08:00','ended_at':'2026-12-08T01:00:00+08:00'}
    result=dispatch(mcp_db['token'],'log_work',args)
    assert result['data']['minutes']==120
    assert dispatch(mcp_db['token'],'log_work',args)==result
    second=dispatch(mcp_db['token'],'log_work',dict(args,request_id='interval-work-2',started_at='2026-12-07T23:30:00+08:00',ended_at='2026-12-08T01:30:00+08:00'))
    with mcp_db['factory']() as db:
        rows=effective_worklogs(db,[task['id']]);assert sum(w.minutes for w in rows)==150
        assert {w.work_date for w in rows}=={'2026-12-07','2026-12-08'}
        assert sum(w.raw_minutes for w in rows)==240


def test_delivery_review_keeps_original_and_returns_advisory_hints(mcp_db):
    from task_center.automation import _latest_deliveries
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.service import dispatch
    task = published_task(mcp_db)
    token = mcp_db['token']
    claim = dispatch(token, 'claim_task', {'request_id':'claim', 'task_id':task['id'], 'expected_version':task['version']})['data']
    args = dict(task_id=task['id'], expected_version=claim['version'], lease_id=claim['lease_id'],
                summary='全面提升了体验。希望这对您有帮助。')
    for i, invalid in enumerate([' ', '文'*501, 1, None]):
        with pytest.raises(AppError) as error:
            dispatch(token, 'submit_result', dict(args, request_id=f'invalid-{i}', delivery_review=invalid))
        assert error.value.code == 'VALIDATION_ERROR'
    for i, invalid in enumerate([[' '], ['字'*151], ['重复']*11, ['检查', 1], None, '非列表']):
        with pytest.raises(AppError) as error:
            dispatch(token, 'submit_result', dict(args, request_id=f'invalid-warning-{i}', quality_warnings=invalid))
        assert error.value.code == 'VALIDATION_ERROR'
    args.update(request_id='submit', delivery_review='核对了图表，尚未实机验证。',
                quality_warnings=['  图片需人工核对 ', '图片需人工核对', '字'*150])
    response = dispatch(token, 'submit_result', args)
    assert dispatch(token, 'submit_result', args) == response
    latest = dispatch(token, 'get_task', {'task_id':task['id']})['data']['latest_delivery']
    with mcp_db['factory']() as db:
        panel = _latest_deliveries(db, [task['id']])[task['id']]
    for row in (response['data'], latest, panel):
        assert row['delivery_review'] == args['delivery_review']
        assert len(row['delivery_review_hints']) == 5
        assert row['delivery_review_hints'][3:] == ['本机提示 · 图片需人工核对', '本机提示 · ' + '字'*150]
    assert panel['summary'] == latest['summary'] == args['summary']


@pytest.mark.asyncio
async def test_workbench_rechecks_permissions_for_cached_uri(mcp_db):
    from types import SimpleNamespace
    from mcp.shared.exceptions import MCPError
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.entrypoints.mcp.server import _list_resources, _read_resource
    ctx = SimpleNamespace(request=SimpleNamespace(headers={'authorization': 'Bearer ' + mcp_db['token']}))
    cached = (await _list_resources(ctx, None)).resources[0]
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).scopes = ['tasks:read']
        db.commit()
    with pytest.raises(MCPError):
        await _read_resource(ctx, cached)
    readonly = (await _list_resources(ctx, None)).resources[0]
    assert readonly.uri.endswith('/read')
    assert '||!false' in (await _read_resource(ctx, readonly)).contents[0].text


def test_legacy_key_can_ignore_new_tools_and_reject_unknown_parameters(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.errors import AppError

    task = published_task(mcp_db)
    args = {'task_id': task['id']}
    original = dispatch(mcp_db['token'], 'get_task', args)['data']
    assert original['id'] == task['id']
    with pytest.raises(AppError) as exc:
        dispatch(mcp_db['token'], 'get_task', {**args, 'organization_id': 'unrelated'})
    assert exc.value.code == 'VALIDATION_ERROR'
    with pytest.raises(AppError) as exc:
        dispatch(mcp_db['token'], 'future_tool', {})
    assert exc.value.code == 'VALIDATION_ERROR'
    assert dispatch(mcp_db['token'], 'get_task', args)['data']['version'] == original['version']
