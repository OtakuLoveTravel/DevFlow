import pytest
from sqlalchemy import select

from task_center import offboarding as flow
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import User, WebSession, Task, Delivery, ProjectMember
from task_center.devices import Device, RunRequest
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.integrations.records import ReportSubscription, Notification
from test_extended import ext_ctx, ext_draft


@pytest.mark.parametrize('role', ['viewer', 'manager', 'member'])
def test_admin_only(ext_ctx, role):
    db, _, alice, *_ = ext_ctx
    alice.role = role
    with pytest.raises(AppError) as err:
        flow.preview_offboarding(db, principal_for_user(alice), 'bob')
    assert err.value.status == 403


def setup_job(ctx):
    db, admin, alice, *_ = ctx
    tid = ext_draft(db, admin)['id']
    db.add(AgentCredential(id='c', name='demo', user_id='alice', token_hash='sensitive',
                           created_by='admin', project_ids=['project']))
    db.flush()
    db.add(Device(id='device', credential_id='c', key_hash='secret', name='device', client='codex',
                  version='1', capabilities=[], enabled=True, last_seen_at='2026'))
    db.flush()
    db.add_all([TaskLease(id='l', task_id=tid, credential_id='c', assignee_id='alice', expires_at='2099'),
                RunRequest(id='r', task_id=tid, device_id='device', user_id='alice', request_id='rr',
                           expected_version=1, expires_at='2099'),
                WebSession(user_id='alice', token_hash='token', csrf='csrf', expires_at='2099'),
                ReportSubscription(id='sub', owner_id='admin', team_id='team', recipients=['a@test']),
                Notification(id='mail', dedupe_key='key', recipient='a@test', subject='subject', body='body', status='pending')])
    db.commit()
    return db, principal_for_user(admin), tid


def test_inactive_account_independent_token_and_replay(ext_ctx):
    db, actor, tid = setup_job(ext_ctx)
    db.get(User, 'alice').active = False
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert plan['counts']['credentials'] == 1
    assert 'sensitive' not in str(plan) and 'a@test' not in str(plan)
    args = ('alice', 'test', plan['preview_version'], {tid:'bob'})
    result = flow.confirm_offboarding(db, actor, *args)
    assert result['status'] == 'complete'
    assert result == flow.confirm_offboarding(db, actor, *args)
    db.expire_all()
    assert not db.get(AgentCredential, 'c').active
    assert not db.get(TaskLease, 'l').active
    assert not db.get(Device, 'device').enabled
    assert db.get(RunRequest, 'r').status == 'cancelled'
    assert db.get(Notification, 'mail').status == 'cancelled'
    assert not db.get(ReportSubscription, 'sub').enabled
    assert not db.scalar(select(WebSession))
    assert db.get(Task, tid).assignee_id == 'bob'
    assert not db.scalar(select(ProjectMember).filter_by(user_id='alice'))
    with pytest.raises(AppError):
        flow.confirm_offboarding(db, actor, 'alice', 'test', plan['preview_version'], {})


def test_stale_and_bad_replacement_do_nothing(ext_ctx):
    db, actor, tid = setup_job(ext_ctx)
    plan = flow.preview_offboarding(db, actor, 'alice')
    with pytest.raises(AppError):
        flow.confirm_offboarding(db, actor, 'alice', 'bad', plan['preview_version'], {tid:'admin'})
    db.get(Task, tid).version += 1
    db.commit()
    with pytest.raises(AppError) as err:
        flow.confirm_offboarding(db, actor, 'alice', 'stale', plan['preview_version'], {tid:'bob'})
    assert err.value.status == 409
    assert db.get(User, 'alice').active and db.get(AgentCredential, 'c').active


def test_failure_stops_and_retry_preserves_delivery(ext_ctx, monkeypatch):
    db, actor, tid = setup_job(ext_ctx)
    db.get(Task, tid).status = 'pending_review'
    db.add(Delivery(id='x', task_id=tid, version=1, created_by='alice'))
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    with monkeypatch.context() as patch:
        def fail(*args):
            raise AppError('VERSION_CONFLICT', 'private data')
        patch.setattr(flow, '_transfer', fail)
        result = flow.confirm_offboarding(db, actor, 'alice', '1', plan['preview_version'], {tid:'bob'})
    assert result['status'] == 'retry' and 'private data' not in str(result)
    assert not db.get(AgentCredential, 'c').active
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert flow.confirm_offboarding(db, actor, 'alice', '2', plan['preview_version'], {tid:'bob'})['status'] == 'complete'
    assert db.get(Delivery, 'x').created_by == 'alice'
    assert not db.get(AgentCredential, 'c').active


def test_simulated_roles_are_scoped_and_read_only(ext_ctx):
    from task_center.models import Project
    db, admin, alice, *_ = ext_ctx
    db.add(Project(id='other', name='独立项目'))
    db.commit()
    actor = principal_for_user(admin)
    for role, count, manages in [('member', 1, False), ('manager', 1, False),
                                 ('viewer', 2, False), ('admin', 2, True)]:
        data = flow.permissions('alice', role, db, actor)
        assert len(data['projects']) == count
        assert all(p['manages'] == manages for p in data['projects'])
    assert alice.role == 'member' and not db.dirty


def test_administrator_cannot_remove_self_and_last_manager(ext_ctx):
    db, admin, *_ = ext_ctx
    actor = principal_for_user(admin)
    with pytest.raises(AppError):
        flow.preview_offboarding(db, actor, 'admin')
    for row in db.scalars(select(ProjectMember)):
        row.role = 'manager' if row.user_id == 'alice' else 'member'
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert plan['blockers']
    with pytest.raises(AppError):
        flow.confirm_offboarding(db, actor, 'alice', 'blocked', plan['preview_version'], {})
    assert db.get(User, 'alice').active


def test_api_forbids_csrf_and_revokes_all_old_clients(ext_ctx):
    from hashlib import sha256
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from task_center.core.security import session_cookie
    from task_center.entrypoints.mcp.service import token_digest, authenticate
    from task_center.records03 import Rule
    from task_center.feature01 import Subscription

    db, actor, tid = setup_job(ext_ctx)
    db.get(AgentCredential, 'c').token_hash = token_digest('test')
    for i in range(4):
        db.add(AgentCredential(id=f'client-{i}', name='demo', user_id='alice', token_hash=token_digest(f'client-{i}'),
                               created_by='alice', project_ids=['project'],scopes=['tasks:read']))
    db.add(WebSession(user_id='admin', token_hash=sha256(b'admin').hexdigest(), csrf='csrf', expires_at='2099'))
    db.add(Rule(id='rule', owner='alice', spec={}))
    db.add(Subscription(id='eventsub', credential_id='c',project_id='project'))
    db.commit()
    app = FastAPI()
    app.include_router(flow.router)
    app.dependency_overrides[flow.get_db] = lambda:db

    @app.exception_handler(AppError)
    async def handler(request, exc):
        return JSONResponse({'code':exc.code},status_code=exc.status)

    client = TestClient(app)
    path = '/api/v1/offboarding/alice'
    assert client.get(path).status_code == 401
    client.cookies.set(session_cookie(), 'admin')
    data = client.get(path).json()
    params = dict(request_id='api', preview_version=data['preview_version'], replacements={tid:'bob'})
    assert client.post(path+'/confirm', json=params).status_code == 403
    assert client.post(path+'/confirm', json=params, headers={'x-csrf-token':'csrf'}).json()['status'] == 'complete'
    assert client.get(path).json()['history'][0]['status'] == 'complete'
    assert not db.get(Rule,'rule').enabled and not db.get(Subscription,'eventsub')
    for i in range(4):
        with pytest.raises(AppError) as err:
            authenticate(db,f'client-{i}',mcp=True)
        assert err.value.status == 401


def test_delegated_credentials_cannot_reactivate(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = principal_for_user(admin)
    alice.role = 'admin'
    for issuer in ('alice', 'bob'):
        db.add(AgentCredential(id=issuer, name='demo', user_id='bob', token_hash='key-'+issuer,
                               created_by=issuer, project_ids=['project']))
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert plan['counts']['delegated'] == 1
    flow.confirm_offboarding(db, actor, 'alice', 'job', plan['preview_version'], {})
    assert not db.get(AgentCredential,'alice').active
    assert db.get(AgentCredential,'bob').active
    assert alice.must_change_password


def test_duplicate_confirm_in_parallel(ext_ctx):
    from concurrent.futures import ThreadPoolExecutor
    db, actor, tid = setup_job(ext_ctx)
    plan = flow.preview_offboarding(db, actor, 'alice')
    db.close()
    def submit(_):
        with ext_ctx[4]() as connection:
            return flow.confirm_offboarding(connection, actor, 'alice', 'same', plan['preview_version'], {tid:'bob'})
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(submit, range(2))
    assert first == second and first['status'] == 'complete'
    assert db.get(Task, tid).version == plan['tasks'][0]['version'] + 1


def test_receipt_migration_preserves_existing_users():
    from pathlib import Path
    from runpy import run_path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect

    file = Path(__file__).resolve().parents[1] / 'migrations/versions/0030_offboarding.py'
    migration = run_path(str(file))
    engine = create_engine('sqlite://')
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE users (id VARCHAR PRIMARY KEY)')
        conn.exec_driver_sql("INSERT INTO users VALUES ('demo')")
        with Operations.context(MigrationContext.configure(conn)):
            migration['upgrade']()
            assert inspect(conn).has_table('offboarding_receipts')
            migration['downgrade']()
            assert not inspect(conn).has_table('offboarding_receipts')
            assert conn.exec_driver_sql('SELECT id FROM users').scalar() == 'demo'
    engine.dispose()


def test_open_handoff_stops_offboarding_before_any_changes(ext_ctx):
    from task_center.execution_records import Handoff
    db, actor, tid = setup_job(ext_ctx)
    db.add(Handoff(task_id=tid, user_id='alice', lease_id='l', version=1,
                   evidence={'summary':'private'}, state='frozen'))
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert plan['blockers'][0]['kind'] == 'handoff'
    assert 'private' not in str(plan)
    with pytest.raises(AppError):
        flow.confirm_offboarding(db, actor, 'alice', 'x', plan['preview_version'], {tid:'bob'})
    assert db.get(User,'alice').active and db.get(TaskLease,'l').active


def test_same_size_scope_change_rejects_old_confirmation(ext_ctx):
    db, actor, tid = setup_job(ext_ctx)
    plan = flow.preview_offboarding(db, actor, 'alice')
    db.get(AgentCredential, 'c').scopes = ['tasks:read']
    db.commit()
    with pytest.raises(AppError) as err:
        flow.confirm_offboarding(db, actor, 'alice', 'x', plan['preview_version'], {tid:'bob'})
    assert err.value.status == 409
    assert db.get(User,'alice').active and db.get(TaskLease,'l').active


def test_activity_sources_are_revoked_only_for_departing_owner(ext_ctx):
    from task_center.integrations.activity_store import Source
    db, actor, tid = setup_job(ext_ctx)
    for uid in ['alice', 'bob']:
        db.add(Source(id=uid, project_id='project', owner=uid, name=uid, token_hash='demo-'+uid))
    db.commit()
    plan = flow.preview_offboarding(db, actor, 'alice')
    assert plan['counts']['sources'] == 1
    assert 'demo-alice' not in str(plan)
    result = flow.confirm_offboarding(db, actor, 'alice', 'sources', plan['preview_version'], {tid:'bob'})
    assert result['status'] == 'complete'
    assert not db.get(Source, 'alice').enabled
    assert db.get(Source, 'bob').enabled
