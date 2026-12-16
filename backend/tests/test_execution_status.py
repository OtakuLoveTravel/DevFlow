"""合成派单与租约记录，不启动执行器。"""
import pytest

from task_center.devices import create_request, timestamp
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.execution_status import public_execution_status
from task_center.models import Task
from test_devices import call, register
from test_mcp import mcp_db, published_task


def test_online_device_and_task_status_do_not_prove_execution(mcp_db):
    task = published_task(mcp_db)
    register(mcp_db['token'])
    key = task['id']
    with mcp_db['factory']() as db:
        db.get(Task, key).status = 'in_progress'
        db.flush()
        assert public_execution_status(db, [], mcp_db['alice']) == {}
        assert public_execution_status(db, [key], mcp_db['admin']) == {}
        assert public_execution_status(db, [key, key, 'missing'], mcp_db['alice']) == {
            key: {'state': 'unknown'}}


@pytest.mark.parametrize('change,state', [
    ('none', 'leased'), ('expiry', 'expired'), ('release', 'inactive'),
    ('revoke', 'revoked'), ('credential_expiry', 'revoked'),
    ('pause', 'invalid'), ('malformed', 'invalid'), ('reassign', None),
])
def test_only_current_personal_lease_is_public(mcp_db, change, state):
    task = published_task(mcp_db)
    key = task['id']
    claim = call(mcp_db['token'], 'claim_task', task_id=key, expected_version=task['version'])
    with mcp_db['factory']() as db:
        lease = db.get(TaskLease, claim['lease_id'])
        credential = db.get(AgentCredential, lease.credential_id)
        if change == 'expiry':
            lease.expires_at = timestamp(-1)
        elif change == 'release':
            lease.active = False
        elif change == 'revoke':
            credential.active = lease.active = False
        elif change == 'credential_expiry':
            credential.expires_at = timestamp(-1)
        elif change == 'pause':
            db.get(Task, key).status = 'paused'
        elif change == 'malformed':
            lease.expires_at = 'private-data'
        elif change == 'reassign':
            db.get(Task, key).assignee_id = 'admin'
        db.flush()
        db.connection().exec_driver_sql('PRAGMA query_only = ON')
        try:
            assert public_execution_status(db, [key], mcp_db['alice']) == (
                {key: {'state': state}} if state else {})
            if change == 'reassign':
                assert public_execution_status(db, [key], mcp_db['admin']) == {key: {'state': 'unknown'}}
            assert not (db.dirty or db.new or db.deleted)
        finally:
            db.connection().exec_driver_sql('PRAGMA query_only = OFF')


def test_pending_request_is_not_a_lease_and_stale_version_fails(mcp_db):
    task = published_task(mcp_db)
    key = task['id']
    device = register(mcp_db['token'])
    actor = mcp_db['alice']
    with mcp_db['factory']() as db:
        create_request(db, actor, dict(task_id=key, device_id=device['id'],
                                    request_id='request-private', expected_version=task['version']))
        assert public_execution_status(db, [key], actor) == {key: {'state': 'pending'}}
        db.get(Task, key).version += 1
        db.flush()
        assert public_execution_status(db, [key], actor) == {key: {'state': 'failed'}}


def test_new_reservation_supersedes_expired_lease(mcp_db):
    from task_center.devices import RunRequest

    task = published_task(mcp_db)
    key = task['id']
    claim = call(mcp_db['token'], 'claim_task', task_id=key, expected_version=task['version'])
    device = register(mcp_db['token'])
    actor = mcp_db['alice']
    with mcp_db['factory']() as db:
        db.get(TaskLease, claim['lease_id']).expires_at = timestamp(-60)
        db.flush()
        request = create_request(db, actor, dict(task_id=key, device_id=device['id'],
                                                request_id='retry-private',
                                                expected_version=db.get(Task, key).version))
        assert public_execution_status(db, [key], actor) == {key: {'state': 'pending'}}
        row = db.get(RunRequest, request['id'])
        row.expires_at = timestamp(-1)
        row.reason = 'private device path'
        db.flush()
        assert public_execution_status(db, [key], actor) == {key: {'state': 'expired'}}


def test_collaborator_requires_current_project_access(mcp_db):
    from sqlalchemy import delete
    from task_center.models import ProjectMember, TaskCollaborator

    key = published_task(mcp_db)['id']
    actor = mcp_db['alice']
    with mcp_db['factory']() as db:
        db.get(Task, key).assignee_id = 'admin'
        db.add(TaskCollaborator(task_id=key, user_id=actor.id))
        db.flush()
        assert public_execution_status(db, [key], actor) == {key: {'state': 'unknown'}}
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == actor.id))
        assert public_execution_status(db, [key], actor) == {}
