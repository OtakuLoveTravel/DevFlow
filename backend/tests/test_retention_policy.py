from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from test_backup_retention import attachment
from test_extended import ext_ctx, ext_draft
from task_center import extended
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import operations as ops, retention
from task_center.models import AuditEvent, File, TaskFile, Task


def test_admin_policy_and_preview(ext_ctx):
    db, admin, alice, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    db.get(File, 'a').created_at = '2020-01-01T00:00:00Z'
    db.add(AuditEvent(id='old', created_at='2020-01-01T00:00:00Z'))
    db.commit()
    assert not extended.cleanup_preview(db, actor)['files']
    for days in [False, 0, -1, 1.2, 36501, '90']:
        with pytest.raises(AppError):
            extended.save_retention(dict(audit_retention_days=days, file_retention_days=None), db, actor)
    policy = dict(audit_retention_days=30, file_retention_days=42)
    with pytest.raises(AppError) as err:
        extended.save_retention(policy, db, principal_for_user(alice))
    assert err.value.status == 403
    assert extended.save_retention(policy, db, actor) == policy
    plan = extended.cleanup_preview(db, actor)
    assert plan['files'] == plan['audits'] == 1
    ext_draft(db, admin)
    db.add(TaskFile(task_id=db.scalar(select(Task.id)), file_id='a'))
    db.commit()
    with pytest.raises(AppError) as err:
        extended.cleanup_execute({'token': plan['token']}, db, actor)
    assert err.value.status == 409
    assert db.get(AuditEvent, 'old')
    plan = extended.cleanup_preview(db, actor)
    assert plan['files'] == 0
    extended.cleanup_execute({'token': plan['token']}, db, actor)
    assert not db.get(AuditEvent, 'old')
    assert (root / 'files/a.txt').exists()
    assert ops.operation_status(db)['cleanup_history'][0]['actor'] == admin.name


def test_snapshot_detail_and_rotation(ext_ctx):
    db, admin, alice, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    ext_draft(db, admin)
    task = db.scalar(select(Task))
    db.get(File, 'a').filename = '任务材料.txt'
    db.add(TaskFile(task_id=task.id, file_id='a'))
    db.commit()
    ops.create_backup(db, actor)
    backup = ops.create_backup(db, actor)
    task.title = '改名后'
    db.commit()
    with pytest.raises(AppError):
        extended.backup_files(backup['id'], db, principal_for_user(alice))
    item, = extended.backup_files(backup['id'], db, actor)
    assert item['filename'] == '任务材料.txt' and '测试任务' in item['tasks'][0]
    assert set(item) == {'id', 'filename', 'tasks', 'created_at', 'size'}
    status = ops.operation_status(db)
    assert status['backup_bytes'] == status['backup_total_bytes'] > 0
    assert status['cleanup_history'][0]['mode'] == 'rotation'


def test_auto_cleanup_expired_unlinked_only(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    attachment(db, root)
    db.get(File,'a').created_at = '2020-01-01T00:00:00Z'
    db.commit()
    extended.save_retention(dict(audit_retention_days=None, file_retention_days=90), db, principal_for_user(admin))
    retention.run_due(db)
    assert db.get(File,'a')
    retention.run_due(db, datetime.now(timezone.utc) + timedelta(days=2))
    assert not db.get(File,'a') and not (root / 'files/a.txt').exists()
    assert ops.operation_status(db)['cleanup_history'][0]['mode'] == 'automatic'


@pytest.mark.parametrize('kind', ['message', 'report', 'delivery'])
def test_indirect_reference_blocks_file_cleanup(ext_ctx, kind):
    from task_center.integrations.records import Message, ReportSnapshot
    from task_center.models import Delivery
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    db.get(File, 'a').created_at = '2020-01-01T00:00:00Z'
    if kind == 'message':
        db.add(Message(conversation_id='test', role='user', file_ids=['a']))
    elif kind == 'report':
        db.add(ReportSnapshot(team_id='team', created_by=admin.id, snapshot_key='s',
                              cutoff='2020-02-01', week_start='2020-01-27',
                              data={'tasks': [{'attachments': [{'id': 'a'}]}]}))
    else:
        ext_draft(db, admin)
        db.add(Delivery(task_id=db.scalar(select(Task.id)), version=1, created_by=admin.id, file_ids=['a']))
    db.commit()
    extended.save_retention(dict(audit_retention_days=None, file_retention_days=1), db, actor)
    assert not extended.cleanup_preview(db, actor)['files']


def test_manual_only_removes_managed_older_backup(ext_ctx, monkeypatch):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    with monkeypatch.context() as patch:
        patch.setattr(ops, '_prune_previous', lambda *a: 0)
        old, latest = [ops.create_backup(db, actor)['id'] for _ in range(2)]
    plan = extended.cleanup_preview(db, actor)
    assert plan['backups'] == 1 and plan['bytes'] > 0
    (root / 'backups' / latest / 'database.sqlite3').write_bytes(b'invalid')
    with pytest.raises(AppError):
        extended.cleanup_execute({'token': plan['token']}, db, actor)
    db.rollback()
    assert (root / 'backups' / old).exists()
    newest = ops.create_backup(db, actor)['id']
    with monkeypatch.context() as patch:
        patch.setattr(ops, '_prune_previous', lambda *a: 0)
        keep = ops.create_backup(db, actor)['id']
    result = extended.cleanup_execute({'token': extended.cleanup_preview(db, actor)['token']}, db, actor)
    assert result['backups'] == 1
    assert not (root / 'backups' / newest).exists()
    assert (root / 'backups' / keep).exists()
