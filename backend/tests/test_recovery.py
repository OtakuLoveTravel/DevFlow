"""Synthetic volumes only."""
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import text

from task_center import recovery as r, restore_isolation
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import operations as ops
from task_center.integrations.records import MailAccount, ReportSnapshot, ReportSubscription
from task_center.entrypoints.mcp.models import AgentCredential
from test_extended import ext_ctx, ext_draft
from test_backup_retention import attachment


def test_admin_only_and_preflight(ext_ctx, monkeypatch):
    db, admin, alice, *_, root = ext_ctx
    monkeypatch.delenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', raising=False)
    with pytest.raises(AppError) as exc:
        r.status(db, principal_for_user(alice))
    assert exc.value.status == 403
    actor = principal_for_user(admin)
    assert not r.status(db, actor)['signing_ready']
    assert not (root / '.signing').exists()
    monkeypatch.setattr(r, '_free', lambda path: 1)
    with pytest.raises(AppError, match='空间'):
        r.create(r.Policy(keep=2), db, actor)
    assert not r.status(db, actor)['points']


def test_points_preserve_existing_online_backup_and_quarantine(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    ext_draft(db, admin)
    db.add(MailAccount(owner_id='admin', email='synthetic@example.invalid', status='active'))
    db.add(ReportSnapshot(team_id='team', created_by='admin', snapshot_key='synthetic',
                          week_start='2026-12-14', cutoff='2026-12-16', data={'tasks': []}))
    db.add(ReportSubscription(owner_id='admin', team_id='team'))
    db.add(AgentCredential(name='test', user_id='admin', created_by='admin', token_hash='synthetic'))
    db.commit()
    from task_center.models import WebSession
    from task_center.workbench_models import TaskIntent
    db.add(TaskIntent(digest='test', request_hash='sample', parameters_hash='test',
                      credential_id=db.scalar(text('select id from agent_credentials')),
                      user_id='admin', task_id=db.scalar(text('select id from tasks')),
                      action='start', expected_version=1, expires_at='2099'))
    db.add(WebSession(user_id='admin', token_hash='synthetic', csrf='test', expires_at='2099'))
    db.commit()
    online = ops.create_backup(db, actor)
    created = [r.create(r.Policy(keep=2), db, actor)['id'] for _ in range(3)]
    assert [p['id'] for p in r.status(db, actor)['points']] == created[::-1][:2]
    assert not (root/'recovery'/created[0]).exists()
    assert (root/'backups'/online['id']).exists()
    result = r.preview(created[-1], db, actor)
    assert result['business']['report_snapshots']['count'] == 1
    assert result['business']['tasks']['count'] == 1
    assert result['business']['files']['count'] == 1
    assert result['quarantined']['agent_credentials'] == 1
    assert result['quarantined']['task_intents'] == 1
    assert db.scalar(text('select count(*) from web_sessions')) == 1
    assert db.scalar(text('select active from agent_credentials')) == 1
    out = root / 'isolated'
    r.restore(root/'recovery'/created[1], out)
    with sqlite3.connect(out/'db/task-center.sqlite3') as conn:
        assert conn.execute('select count(*) from web_sessions').fetchone() == (0,)
        assert conn.execute('select count(*) from task_intents').fetchone() == (0,)
        assert conn.execute('select active from agent_credentials').fetchone() == (0,)
        assert conn.execute('select enabled from report_subscriptions').fetchone() == (0,)
        assert conn.execute('select status from mail_accounts').fetchone() == ('disabled',)
    with pytest.raises(AppError):
        r.restore(root/'recovery'/created[1], out)
    (root/'recovery'/created[-1]/'files/a.txt').write_bytes(b'corrupt')
    with pytest.raises(AppError):
        r.preview(created[-1], db, actor)


def test_upgrade_previous_volume(tmp_path, monkeypatch):
    source = tmp_path/'old.sqlite3'
    command.upgrade(r.config(source), '0029')
    with sqlite3.connect(source) as db:
        db.execute("insert into users(id,name,role,password_hash,active) values ('u','A','admin','x',1)")
        db.execute("insert into teams(id,name,manager_id) values ('g','T','u')")
        db.execute("insert into projects(id,name) values ('p','P')")
        db.execute("insert into tasks(id,number,title,project_id,owner_team_id,created_by,status) values ('t','T','T','p','g','u','todo')")
        db.execute("insert into deliveries(id,task_id,version,created_by) values ('d','t',1,'u')")
    from sqlalchemy import create_engine
    engine = create_engine(f'sqlite:///{source}')
    monkeypatch.setattr(ops, 'engine', engine)
    point = tmp_path/'backup'
    point.mkdir()
    ops._write_snapshot(point)
    result = r.restore(point, tmp_path/'new', upgrade=True)
    assert result['business']['deliveries']['count'] == 1
    assert result['revision'] == r.head()
    with sqlite3.connect(tmp_path/'new'/'db'/'task-center.sqlite3') as upgraded:
        assert upgraded.execute('select attribution from deliveries').fetchone()==(None,)
        upgraded.execute("""update deliveries set attribution='{"mode":"direct"}' where id='d'""")
        assert r._digest(upgraded)['deliveries']!=result['business']['deliveries']
    with sqlite3.connect(source) as db:
        assert db.execute('select version_num from alembic_version').fetchone()[0] == '0029'
    engine.dispose()


def test_trusted_manifest_and_offline_command(ext_ctx, tmp_path):
    import subprocess
    import sys
    db, admin, *_, root = ext_ctx
    info = r.create(r.Policy(keep=1), db, principal_for_user(admin))
    source = root/'recovery'/info['id']
    exe = [sys.executable, str(Path(__file__).parents[2]/'scripts/recovery.py'), str(source),
           str(tmp_path/'copy'), '--manifest-sha256']
    assert subprocess.run([*exe, '0'*64], capture_output=True).returncode != 0
    assert not (tmp_path/'copy').exists()
    subprocess.run([*exe, info['manifest_sha256']], check=True, capture_output=True)
    assert (tmp_path/'copy/db/task-center.sqlite3').exists()


def test_retention_skips_unmanaged_data(ext_ctx):
    db, admin, *_, root = ext_ctx
    actor = principal_for_user(admin)
    point = r.create(r.Policy(keep=1), db, actor)
    extra = root/'recovery'/point['id']/'manual.txt'
    extra.write_text('keep me')
    assert r.create(r.Policy(keep=1), db, actor)['cleanup_pending'] == 1
    assert extra.read_text() == 'keep me'


def test_api_requires_browser_admin_and_csrf(ext_ctx):
    import hashlib
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from fastapi.responses import JSONResponse
    from task_center.core.security import session_cookie
    from task_center.models import WebSession
    db, admin, alice, *_, root = ext_ctx
    app = FastAPI()
    app.include_router(r.router)
    app.dependency_overrides[r.get_db] = lambda: db

    @app.exception_handler(AppError)
    async def on_error(request, exc):
        return JSONResponse({'code': exc.code}, status_code=exc.status)

    client = TestClient(app)
    path = '/api/v1/operations/recovery'
    assert client.get(path).status_code == 401
    for actor in (alice, admin):
        db.add(WebSession(user_id=actor.id, token_hash=hashlib.sha256(actor.id.encode()).hexdigest(),
                          csrf='csrf', expires_at='2099-01-01T00:00:00+00:00'))
        db.commit()
        client.cookies.set(session_cookie(), actor.id)
        assert client.get(path).status_code == (200 if actor == admin else 403)
        assert client.post(path, json={'keep':1}).status_code == 403
    client.headers['x-csrf-token'] = 'csrf'
    assert client.post(path, json={'keep':0}).status_code == 422
    point = client.post(path, json={'keep':3}).json()
    assert client.post(f"{path}/{point['id']}/preview").json()['restored']


def test_serialized_with_online_backup_and_audited(ext_ctx):
    from sqlalchemy import select
    from task_center.models import AuditEvent

    db, admin, *_, root = ext_ctx
    actor = principal_for_user(admin)
    with ops.backup_lock(), pytest.raises(AppError) as exc:
        r.create(r.Policy(keep=1), db, actor)
    assert exc.value.code == 'BACKUP_BUSY'
    assert not (root/'recovery').exists()
    point = r.create(r.Policy(keep=1), db, actor)
    r.preview(point['id'], db, actor)
    events = db.scalars(select(AuditEvent).where(AuditEvent.action.like('recovery.%'))).all()
    assert {e.action for e in events} == {'recovery.create', 'recovery.preview'}
    assert all(e.actor_id == actor.id and e.details['id'] == point['id'] for e in events)
    assert all(set(e.details) <= {'id', 'keep'} for e in events)


def test_reject_agent_and_tampered_point(ext_ctx):
    from dataclasses import replace
    db, admin, *_, root = ext_ctx
    actor = principal_for_user(admin)
    agent = replace(actor, agent_id='mcp')
    with pytest.raises(AppError) as exc:
        r.create(r.Policy(keep=1), db, agent)
    assert exc.value.status == 403
    point = r.create(r.Policy(keep=2), db, actor)
    manifest = root/'recovery'/point['id']/'manifest.json'
    manifest.write_text(manifest.read_text()+'\n')
    with pytest.raises(AppError) as exc:
        r.preview(point['id'], db, actor)
    assert exc.value.code == 'INVALID_POINT'
    with pytest.raises(AppError) as exc:
        r.preview('../backups', db, actor)
    assert exc.value.status == 404
    assert r.create(r.Policy(keep=1), db, actor)['cleanup_pending'] == 1
    assert manifest.exists()


def test_relay_drill_and_fail_closed_validation(ext_ctx, monkeypatch):
    from task_center.workbench_models import CodexRelay
    db, admin, *_, root = ext_ctx
    tid = ext_draft(db, admin)['id']
    db.add(AgentCredential(id='c', name='test', user_id='admin', created_by='admin', token_hash='test'))
    db.flush()
    from task_center.devices import Device
    db.add(Device(id='device', credential_id='c', key_hash='test', name='demo', client='codex',
                  version='1', capabilities=['workbench'], enabled=False, mode='interactive', last_seen_at='2026'))
    for state in ['pending', 'running', 'submitted']:
        db.add(CodexRelay(id=state, intent_digest=state, task_id=tid, user_id='admin', project_id='project',
                          credential_id='c', device_id='device', version=1, branch='test', revision='test',
                          sessions=[], state=state, created_at='2026', expires_at='2099'))
    db.commit()
    actor = principal_for_user(admin)
    created = r.create(r.Policy(keep=1), db, actor)
    source = root/'recovery'/created['id']
    result = r.restore(source, root/'offline')
    assert result['quarantined']['agent_devices'] == 1
    assert result['quarantined']['codex_relays'] == 2
    with sqlite3.connect(root/'offline/db/task-center.sqlite3') as conn:
        assert dict(conn.execute('select id, state from codex_relays')) == {
            'pending':'revoked', 'running':'revoked', 'submitted':'submitted'}
    assert db.get(CodexRelay, 'running').state == 'running'
    monkeypatch.setattr(restore_isolation, '_quarantine', lambda conn: {})
    with pytest.raises(AppError, match='隔离'):
        r.restore(source, root/'unsafe')
    assert not (root/'unsafe').exists()


def test_legacy_cli_and_preview_quarantine_before_publish(ext_ctx, monkeypatch):
    import subprocess
    import sys
    from task_center.devices import Device
    from task_center.integrations.records import Notification
    from task_center.workbench_models import CodexRelay

    db, admin, *_, root = ext_ctx
    task = ext_draft(db, admin)
    db.add(AgentCredential(id='c', name='demo', user_id=admin.id, created_by=admin.id, token_hash='synthetic'))
    db.flush()
    db.add_all([
        Device(id='device', credential_id='c', key_hash='example', name='example', client='codex',
               version='1', capabilities=['workbench'], enabled=False, mode='interactive', last_seen_at='2026'),
        CodexRelay(id='relay', intent_digest='demo', task_id=task['id'], user_id=admin.id, project_id='project',
                   credential_id='c', device_id='device', version=1, branch='test', revision='test',
                   sessions=[], state='running', created_at='2026', expires_at='2099'),
        Notification(id='mail', dedupe_key='test', recipient='user@example.invalid', subject='test',
                     body='test', status='pending'),
        ReportSubscription(owner_id=admin.id, team_id='team'),
    ])
    db.commit()
    backup = ops.create_backup(db, principal_for_user(admin))
    source = root/'backups'/backup['id']
    before = ops.sha256(source/'database.sqlite3')
    out = root/'legacy'
    out.mkdir()
    command = [sys.executable, str(Path(__file__).parents[2]/'scripts/restore.py'), str(source), str(out)]
    subprocess.run(command, check=True, cwd=root, capture_output=True)
    with sqlite3.connect(out/'db/task-center.sqlite3') as conn:
        assert conn.execute('select active from agent_credentials').fetchone() == (0,)
        assert conn.execute('select paused from agent_devices').fetchone() == (1,)
        assert conn.execute('select state from codex_relays').fetchone() == ('revoked',)
        assert conn.execute('select status from notification_outbox').fetchone() == ('cancelled',)
        assert conn.execute('select enabled from report_subscriptions').fetchone() == (0,)
        assert conn.execute('select id from tasks').fetchone() == (task['id'],)
    assert ops.sha256(source/'database.sqlite3') == before and db.get(AgentCredential,'c').active
    assert db.get(CodexRelay, 'relay').state == 'running'
    assert db.get(Notification, 'mail').status == 'pending'
    target = root/'empty'
    target.mkdir()
    monkeypatch.setattr(restore_isolation, '_quarantine', lambda conn:{})
    with pytest.raises(AppError, match='隔离'):
        ops.restore_backup(source, target)
    assert not list(target.iterdir())
    with pytest.raises(AppError, match='隔离'):
        ops.preview_restore(db, backup['id'])
