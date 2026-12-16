"""退回保留原交付和已验收事实，重开后所有写操作重新校验任务版本。"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import Task, TaskEvent, TaskReview
from task_center.services import TaskService
from test_core import ctx, draft


@pytest.fixture
def accepted(ctx):
    db, admin, alice, _, _ = ctx
    manager = TaskService(db, principal_for_user(admin))
    executor = TaskService(db, principal_for_user(alice))
    t = draft(db, admin)
    t = manager.action(t['id'], 'publish', {'expected_version': t['version']})
    t = executor.action(t['id'], 'start', {'expected_version': t['version']})
    t = executor.action(t['id'], 'submit', {'expected_version': t['version'], 'summary': '已修复列表分页'})
    delivery = manager.list_deliveries(t['id'])[0]
    t = manager.action(t['id'], 'accept', {'expected_version': t['version'], 'delivery_id': delivery['id']})
    assert 'return_accepted' in t['allowed_actions']
    return manager, executor, t, delivery


def test_return_and_verify_second_delivery(ctx, accepted):
    db, *_ = ctx
    manager, executor, t, v1 = accepted
    ident = t['id']
    released = manager.action(ident, 'release', {'expected_version': t['version']})
    returned = manager.action(ident, 'return_accepted', dict(
        expected_version=released['version'], delivery_id=v1['id'], delivery_version=1,
        reason='  第二页返回时未保留排序  '))
    assert returned['status'] == 'in_progress' and returned['progress'] == 90
    assert returned['returned_for_changes'] and not returned['completed_at'] and not returned['accepted_at']
    assert returned['actual_release_at'] == released['actual_release_at']
    assert 'return_accepted' not in returned['allowed_actions']
    row = db.scalar(select(TaskEvent).where(TaskEvent.action == 'return_accepted'))
    assert row.details['previous_accepted_at'] == t['accepted_at']
    assert row.details['previous_release_at'] == released['actual_release_at']
    assert row.details['reason'] == '第二页返回时未保留排序'
    reviews = executor.list_deliveries(ident)[0]['reviews']
    assert [x['result'] for x in reviews] == ['accept', 'return_accepted']
    assert reviews[-1]['reason'] == row.details['reason']
    again = executor.action(ident, 'submit', dict(expected_version=returned['version'], summary='补充排序参数回传'))
    assert not again['returned_for_changes']
    v2, old = manager.list_deliveries(ident)
    assert v2['version'] == 2 and old['id'] == v1['id'] and old['reviews'] == reviews
    with pytest.raises(AppError) as exc:
        manager.action(ident, 'accept', dict(expected_version=again['version'], delivery_id=v1['id']))
    assert exc.value.code == 'VERSION_CONFLICT'
    db.rollback()
    done = manager.action(ident, 'accept', dict(expected_version=again['version'], delivery_id=v2['id']))
    assert done['status'] == 'accepted' and done['delivery_count'] == 2


def test_return_accepted_guardrails(ctx, accepted):
    db, admin, *_ = ctx
    manager, executor, t, v1 = accepted
    data = dict(expected_version=t['version'], delivery_id=v1['id'], reason='需补齐步骤')
    proxy = TaskService(db, replace(principal_for_user(admin), agent_id='test',
                                   project_ids=['project'], scopes=['tasks:manage']), member_operations=True)
    for actor, patch, code in [
        (executor, {}, 'FORBIDDEN'), (proxy, {}, 'FORBIDDEN'),
        (manager, {'reason': ' \n '}, 'VALIDATION_ERROR'),
        (manager, {'delivery_id': None}, 'VERSION_CONFLICT'),
        (manager, {'delivery_id': 'other'}, 'VERSION_CONFLICT'),
        (manager, {'delivery_version': 2}, 'VERSION_CONFLICT'),
        (manager, {'expected_version': t['version'] - 1}, 'VERSION_CONFLICT'),
    ]:
        with pytest.raises(AppError) as exc:
            actor.action(t['id'], 'return_accepted', {**data, **patch})
        assert exc.value.code == code
        db.rollback()
    assert manager.get_task(t['id'])['status'] == 'accepted'
    assert db.scalar(select(TaskReview).where(TaskReview.result == 'return_accepted')) is None


def test_return_accepted_race(ctx, accepted):
    db, admin, _, _, factory = ctx
    _, _, t, delivery = accepted
    principal = principal_for_user(admin)
    gate = Barrier(2)
    def submit(_):
        with factory() as session:
            gate.wait()
            try:
                TaskService(session, principal).action(t['id'], 'return_accepted', dict(
                    expected_version=t['version'], delivery_id=delivery['id'], reason='需复测'))
                return 'ok'
            except AppError as error:
                session.rollback()
                return error.code
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(submit, range(2)))
    assert results.count('ok') == 1 and set(results) <= {'ok', 'INVALID_TRANSITION', 'VERSION_CONFLICT'}
    assert len(list(db.scalars(select(TaskReview).where(TaskReview.result == 'return_accepted')))) == 1


@pytest.mark.parametrize('assigned', [True, False])
def test_return_imported_without_delivery(ctx, assigned):
    db, admin, *_ = ctx
    manager = TaskService(db, principal_for_user(admin))
    t = draft(db, admin)
    model = db.get(Task, t['id'])
    model.status, model.source_status = 'accepted', '已完成'
    if not assigned:
        model.assignee_id = None
    db.commit()
    t = manager.action(t['id'], 'return_accepted', dict(expected_version=t['version'], reason='客户复验未通过'))
    assert t['status'] == ('in_progress' if assigned else 'todo')
    assert t['returned_for_changes'] and t['return_reason']=='客户复验未通过'
    assert t['delivery_count']==0 and t['latest_delivery_at'] is None
    listed = next(row for row in manager.list_tasks({}) if row['id']==t['id'])
    assert listed['return_reason']==t['return_reason']
    assert not manager.list_deliveries(t['id'])
    assert db.scalar(select(TaskEvent).where(TaskEvent.action == 'return_accepted')).details['historical_without_delivery']
