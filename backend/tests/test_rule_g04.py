"""G04 送验前核对接收人，送验后仅向有权的项目主管提示。"""
import pytest
from sqlalchemy import select

from task_center.models import Delivery, TaskEvent
from test_api import api_ctx
from test_rule_f08 import notices, submit
from test_rule_f11 import current, post
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import action, draft


def marked(c, owners=('alice',)):
    return action(c, draft(c, assignee_id='bob', acceptor_id='alice', owner_ids=list(owners)).json(), 'publish')


@pytest.mark.parametrize('quick', [False, True])
def test_no_reviewer_before_submission_no_partial_write(api_ctx, quick):
    c, login, factory, _ = api_ctx
    login('admin')
    task = marked(c)
    if not quick:
        task = action(c, task, 'start')
    downgrade(c)
    login('bob')
    op = 'submit-own' if quick else 'submit'
    params = dict(summary='保留本次交付内容')
    if quick:
        params['request_id'] = 'g04-without-reviewer'
    response = post(c, task, op, **params)
    assert response.status_code == 409 and response.json()['code'] == 'ACCEPTOR_BLOCKED'
    row = current(c, task)
    assert row['review_recipient_missing'] and row['version'] == task['version']
    assert row['status'] == task['status'] and {'submit','submit_own'}.isdisjoint(row['allowed_actions'])
    with factory() as db:
        assert db.scalar(select(Delivery).where(Delivery.task_id == task['id'])) is None
        if quick:
            assert not db.scalar(select(TaskEvent).where(TaskEvent.task_id == task['id'],TaskEvent.action == 'start'))
    login('admin')
    fixed = action(c, row, 'reassign', acceptor_id='admin', reason='主管接收')
    assert post(c, row, 'reassign', acceptor_id='admin', reason='过期').status_code == 409
    login('bob')
    assert action(c, fixed, op, **params)['status'] == 'pending_review'


@pytest.mark.parametrize('quick', [False, True])
def test_other_eligible_owner_gets_one_review(api_ctx, quick):
    c, login, factory, _ = api_ctx
    login('admin')
    task = marked(c, ['alice','admin'])
    downgrade(c)
    login('bob')
    assert not current(c, task).get('review_recipient_missing')
    sent = (action(c, task, 'submit-own', summary='快捷送验', request_id='g04-other-owner')
            if quick else submit(c, task))
    assert [m['kind'] for m in notices(factory,sent)] == ['review']
    assert not notices(factory,sent,'alice')
    assert sent['acceptor_id'] == 'alice'


@pytest.mark.parametrize('resolution', ['accept','reject','restore','owner'])
def test_after_submission_manager_only_until_recipient_recovers(api_ctx, resolution):
    c, login, factory, _ = api_ctx
    login('admin')
    sent = submit(c, marked(c))
    assert not notices(factory,sent)
    downgrade(c)
    row = current(c,sent)
    assert row['review_recipient_missing'] and {'accept','reject'} <= set(row['allowed_actions'])
    assert [m['kind'] for m in notices(factory,sent)] == ['coordination']
    assert not notices(factory,sent,'bob') and not notices(factory,sent,'alice')
    change_project(c,'paused')
    assert not notices(factory,sent)
    change_project(c,'active')
    assert len(notices(factory,sent)) == 1
    assert current(c,sent)['version'] == sent['version']
    if resolution == 'restore':
        assert c.patch('/api/v1/users/alice',json={'role':'member'}).status_code == 200
        assert not notices(factory,sent)
        assert [m['kind'] for m in notices(factory,sent,'alice')] == ['review']
    elif resolution == 'owner':
        action(c,sent,'set_owners',owner_ids=['admin'])
        assert [m['kind'] for m in notices(factory,sent)] == ['review']
    else:
        done = action(c,sent,resolution,reason='核对签收')
        assert done['status'] == ('accepted' if resolution == 'accept' else 'in_progress')
        assert done['acceptor_id'] == 'alice' and not notices(factory,sent)
