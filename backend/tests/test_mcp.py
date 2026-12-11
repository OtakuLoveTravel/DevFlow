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


def test_mcp_tool_contract_has_no_supervisor_actions():
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    names = set(TOOL_SCHEMAS)
    assert {'list_my_tasks', 'create_task', 'claim_task', 'update_progress', 'submit_result'} <= names
    assert not names.intersection({'publish_task', 'accept_task', 'reassign_task', 'cancel_task'})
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
    with factory() as db:
        db.add_all([User(id='admin', email='admin@test.local', name='管理员', password_hash=hash_password('Admin123!'), role='admin'), User(id='alice', email='alice@test.local', name='成员甲', password_hash=hash_password('Member123!'), role='member'), User(id='bob', email='bob@test.local', name='成员乙', password_hash=hash_password('Member123!'), role='member')])
        db.flush()
        db.add_all([Team(id='team1', name='一队', manager_id='admin'), Team(id='team2', name='二队', manager_id='admin'), Project(id='p1', name='项目一'), Project(id='p2', name='项目二')])
        db.flush()
        db.add_all([TeamMember(team_id='team1', user_id='alice', role='member'), TeamMember(team_id='team2', user_id='bob', role='member'), ProjectMember(project_id='p1', user_id='alice', role='member'), ProjectMember(project_id='p2', user_id='bob', role='member'), ProjectTeam(project_id='p1', team_id='team1'), ProjectTeam(project_id='p2', team_id='team2')])
        db.commit()
        credential = issue_credential(db, admin, {'name': '测试执行Agent', 'user_id': 'alice', 'project_ids': ['p1'], 'scopes': ['tasks:read', 'tasks:create', 'tasks:claim', 'tasks:write', 'worklogs:write', 'files:read', 'files:write', 'results:submit', 'recommendations:read']})
    yield {'factory': factory, 'token': credential['token'], 'credential_id': credential['id'], 'admin': admin, 'tmp_path': tmp_path}
    engine.dispose()


def new_draft(context, title='MCP 新增任务', **overrides):
    from task_center.entrypoints.mcp.service import dispatch
    args = {'title': title, 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development', **overrides}
    return dispatch(context['token'], 'create_task', {'request_id': f'create-{title}', 'task': args})['data']


def published_task(context, **overrides):
    from task_center.services import TaskService
    data = new_draft(context, assignee_id='alice', acceptor_id='admin', acceptance_criteria='测试通过并提交证据', due_date='2026-12-31', **overrides)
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


def test_reassignment_invalidates_old_lease_and_allows_new_owner_immediately(mcp_db):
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
