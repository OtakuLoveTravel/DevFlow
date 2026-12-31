"""G02。历史待验收任务按实际分工复核，有无归档交付分别验证。"""
import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from task_center.api import patch_user
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.inbox import get_notifications
from task_center.models import ARCHIVED_DELIVERY, Delivery, Task, TaskEvent, TaskReview, User
from task_center.services import TaskService
from test_workbook_import import database, importer, workbook


def imported(tmp_path, shape, archive):
    path = workbook(tmp_path)
    source = load_workbook(path)
    sheet = source.active
    sheet['D3'], sheet['Q3'] = '开发完成（等待测试）', '签字甲'
    if shape != 'none':
        sheet['J3'] = '开发甲,开发乙,开发丙' if shape in ('mixed', 'all-viewers') else '开发甲,开发乙'
    if archive:
        sheet['P3'] = '2026-01-04'
    source.save(path)
    source.close()
    db, admin = database(tmp_path)
    mod = importer()
    key = mod.apply_workbook(db, admin, mod.parse_workbook(path), tmp_path/'volume')['created_task_ids'][1]
    if shape not in ('none', 'staffed', 'viewer-primary'):
        # 新导入首人为主办。模拟老库留下共同执行人但没有主办的记录。
        db.get(Task, key).assignee_id = None
        db.commit()
    initial = TaskService(db, admin).get_task(key)
    if shape in ('viewer-alone', 'viewer-restored', 'viewer-primary', 'mixed', 'all-viewers'):
        people = [initial['assignee_id']] if shape == 'viewer-primary' else initial['collaborator_ids']
        for uid in people if shape == 'all-viewers' else people[:1]:
            patch_user(uid, dict(role='viewer'), admin, db)
            if shape == 'viewer-restored':
                patch_user(uid, dict(role='member'), admin, db)
    db.expire_all()
    reviewer = principal_for_user(db.get(User, initial['acceptor_id']))
    return db, admin, reviewer, initial


def decide(service, row, action='accept', **fields):
    return service.action(row['id'], action, dict(expected_version=row['version'], **fields))


def denied(code, service, row, action='accept', **fields):
    with pytest.raises(AppError) as err:
        decide(service, row, action, **fields)
    assert err.value.code == code
    service.db.rollback()


@pytest.mark.parametrize('shape', ['none', 'staffed', 'only-collab', 'viewer-alone', 'viewer-restored', 'viewer-primary'])
@pytest.mark.parametrize('archive', [False, True], ids=['plain', 'archive'])
def test_imported_review_matrix(tmp_path, shape, archive):
    db, _, reviewer, initial = imported(tmp_path, shape, archive)
    key = initial['id']
    blocked = shape in ('viewer-alone', 'viewer-primary')
    engine = db.get_bind()
    with db:
        service = TaskService(db, reviewer)
        row = service.get_task(key)
        assert row['status'] == 'pending_review' and row['version'] == initial['version']
        assert bool(row['assignee_id']) == (shape in ('staffed', 'viewer-primary'))
        assert len(row['collaborator_ids']) == int(shape != 'none')
        assert bool(row.get('needs_coordination')) == bool(row.get('assignment_blocked')) == blocked
        assert ('accept' in row['allowed_actions']) == (not blocked)
        assert 'reject' in row['allowed_actions']
        inbox = [v['kind'] for v in get_notifications(db, reviewer)['items'] if v.get('task_id') == key]
        assert inbox == ['coordination' if blocked else 'review']
        if blocked:
            denied('ASSIGNMENT_BLOCKED', service, row)
        else:
            assert decide(service, row)['status'] == 'accepted'
    # 另开会话查库，避免把内存中的状态变化当成已提交的验收结果。
    with Session(engine) as check:
        task = check.get(Task, key)
        assert task.status == ('pending_review' if blocked else 'accepted')
        assert task.version == row['version'] + int(not blocked)
        assert bool(task.accepted_at) == (not blocked)
        events = list(check.scalars(select(TaskEvent).filter_by(task_id=key, action='accept')))
        assert [e.actor_id for e in events] == ([] if blocked else [reviewer.id])
        deliveries = list(check.scalars(select(Delivery).filter_by(task_id=key)))
        assert [d.summary for d in deliveries] == ([ARCHIVED_DELIVERY] if archive else [])
        reviews = list(check.scalars(select(TaskReview).filter_by(task_id=key)))
        assert [(r.delivery_id, r.reviewer_id, r.result) for r in reviews] == (
            [(deliveries[0].id, reviewer.id, 'accept')] if archive and not blocked else [])


@pytest.mark.parametrize('shape', ['mixed', 'all-viewers'])
def test_multiple_collaborators(tmp_path, shape):
    db, _, reviewer, row = imported(tmp_path, shape, True)
    with db:
        service = TaskService(db, reviewer)
        assert len(row['collaborator_ids']) == 2
        if shape == 'mixed':
            assert decide(service, row)['status'] == 'accepted'
        else:
            denied('ASSIGNMENT_BLOCKED', service, row)
            assert service.get_task(row['id'])['status'] == 'pending_review'


@pytest.mark.parametrize('archive', [False, True], ids=['plain', 'archive'])
def test_blocked_review_can_reject_reassign_and_resubmit(tmp_path, archive):
    db, admin, reviewer, row = imported(tmp_path, 'viewer-alone', archive)
    with db:
        service = TaskService(db, reviewer)
        key = row['id']
        denied('ASSIGNMENT_BLOCKED', service, row)
        denied('VALIDATION_ERROR', service, row, 'reject', reason=' ')
        rejected = decide(service, row, 'reject', reason='请重新核对材料')
        assert rejected['status'] == 'in_progress' and rejected['progress'] == 90
        assert rejected['collaborator_ids'] == row['collaborator_ids']
        worker = principal_for_user(db.scalar(select(User).filter_by(username='开发甲')))
        assigned = decide(TaskService(db, admin), rejected, 'reassign', assignee_id=worker.id,
                          collaborator_ids=[], reason='明确接手人')
        pending = decide(TaskService(db, worker), assigned, 'submit', summary='补齐原始材料')
        assert pending['status'] == 'pending_review' and 'accept' in service.get_task(key)['allowed_actions']
        denied('VERSION_CONFLICT', service, row)
        assert decide(service, pending)['status'] == 'accepted'
        denied('INVALID_TRANSITION', service, pending)
        assert db.query(TaskEvent).filter_by(task_id=key, action='accept').count() == 1
        assert db.query(Delivery).filter_by(task_id=key).count() == 1 + int(archive)
        assert db.query(TaskReview).filter_by(task_id=key, result='accept').count() == 1


def test_recheck_roles_for_an_open_review_and_rollback(tmp_path):
    db, admin, reviewer, row = imported(tmp_path, 'only-collab', True)
    key = row['id']
    with db:
        signer = TaskService(db, reviewer)
        assert 'accept' in signer.get_task(key)['allowed_actions']
        outsider = principal_for_user(db.scalar(select(User).filter_by(username='开发甲')))
        denied('FORBIDDEN', TaskService(db, outsider), row)
        uid, = row['collaborator_ids']
        with Session(db.get_bind()) as other:
            patch_user(uid, dict(role='viewer'), admin, other)
        denied('ASSIGNMENT_BLOCKED', signer, row)
        with Session(db.get_bind()) as other:
            patch_user(uid, dict(role='member'), admin, other)
        db.info['defer_commit'] = True
        assert decide(signer, row)['status'] == 'accepted'
        db.rollback()
        db.info.pop('defer_commit')
        assert signer.get_task(key)['version'] == row['version']
        assert not db.scalar(select(TaskEvent.id).filter_by(task_id=key, action='accept'))
        assert not db.scalar(select(TaskReview.id).filter_by(task_id=key))
        assert decide(signer, row)['status'] == 'accepted'
        assert db.query(TaskReview).filter_by(task_id=key).count() == 1
