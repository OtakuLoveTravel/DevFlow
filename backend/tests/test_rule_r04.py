"""只读身份、保留线下分工、降权交接及恢复项目。"""
import pytest
from sqlalchemy import select
from task_center.models import Task, Delivery, User
from task_center.integrations.records import Notification
from test_api import api_ctx
from test_ticket_workflow import TASKS, action, draft
from test_batch_publish import publish, assert_drafts_unchanged
from test_rule_r03 import change_project


def downgrade(c):
    assert c.patch('/api/v1/users/alice', json={'role': 'viewer'}).status_code == 200


@pytest.mark.parametrize('others', [[], ['bob']])
def test_read_only_primary_must_be_replaced_explicitly(api_ctx, others):
    c, login, factory, _ = api_ctx
    login('admin')
    downgrade(c)
    reader = draft(c, collaborator_ids=others, acceptor_id='admin').json()
    normal = draft(c, assignee_id='bob', acceptor_id='admin').json()
    assert reader['assignment_blocked'] and 'publish' not in reader['allowed_actions']
    response = c.post(f"{TASKS}/{reader['id']}/publish", json={
        'expected_version':reader['version'], 'assignee_id':'bob'})
    assert response.status_code == 409 and response.json()['code'] == 'ASSIGNMENT_BLOCKED'
    assert publish(c, normal, reader).status_code == 409
    assert_drafts_unchanged(factory, normal, reader)
    updated = action(c, reader, 'reassign', assignee_id='bob', collaborator_ids=[], reason='确认主办')
    assert action(c, updated, 'publish')['assignee_id'] == 'bob'
    waiting = action(c, draft(c, assignee_id=None).json(), 'publish')
    login('bob')
    assert action(c, waiting, 'claim')['assignee_id'] == 'bob'


def test_waiting_with_collaborators_keeps_claim_and_no_broadcast(api_ctx):
    c,login,factory,_=api_ctx
    login('admin')
    downgrade(c)
    viewer_only=draft(c,assignee_id=None,collaborator_ids=['alice']).json()
    active=draft(c,assignee_id=None,collaborator_ids=['bob']).json()
    assert publish(c,viewer_only).status_code==409
    assert action(c,active,'publish')['assignee_id'] is None
    with factory() as db:
        assert not db.scalar(select(Notification))


def test_offline_assignee_one_delivery_authorized_operator(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    assert c.patch('/api/v1/users/alice', json={'active':False}).status_code == 200
    task = action(c, draft(c, collaborator_ids=['bob'], acceptor_id='admin').json(), 'publish')
    login('bob')
    started = action(c, task, 'start')
    sent = action(c, started, 'submit', summary='代录。现场核验人 alice 无网页登录，附件见线下交接记录 23 号')
    login('admin')
    done = action(c, sent, 'accept')
    assert done['assignee_id'] == 'alice' and done['delivery_count'] == 1
    with factory() as db:
        delivery, = db.scalars(select(Delivery).where(Delivery.task_id==done['id']))
        assert delivery.created_by == 'bob' and 'alice' in delivery.summary
        assert not db.get(User, 'alice').active
        from task_center.integrations.reporting import summary
        from task_center.core.security import principal_for_user
        report = summary(db,principal_for_user(db.get(User,'admin')),{'team_id':'team'})
        assert report['totals']['accepted']==1
        assert {r['user_id']:r['accepted'] for r in report['by_member'] if r['accepted']}=={'alice':1}


def test_reviewer_handover_requires_manager_and_atomic_version(api_ctx):
    c, login, _, _ = api_ctx
    login('admin')
    item = action(c, draft(c, assignee_id=None, acceptor_id='alice').json(), 'publish')
    url = TASKS+'/'+item['id']
    body = dict(expected_version=item['version'], assignee_id='bob', acceptor_id='admin', reason='交接')
    assert c.post(url+'/reassign', json=body).status_code == 409
    downgrade(c)
    login('bob')
    row = c.get(url).json()
    assert row['acceptor_blocked'] and 'reassign' not in row['allowed_actions']
    assert c.post(url+'/reassign', json=body).status_code == 403
    assert c.post(url+'/claim', json=body).status_code == 409
    login('admin')
    for bad in ('alice', 'unknown', '', None, ['admin']):
        r = c.post(url+'/reassign', json={**body,'acceptor_id':bad})
        assert r.status_code == 400 and r.json()['code'] == 'VALIDATION_ERROR'
    for change in ({'expected_version':item['version']-1}, {'assignee_id':'alice'}):
        assert c.post(url+'/reassign', json={**body,**change}).status_code == 409
    assert c.patch(url, json={'expected_version':item['version'],'acceptor_id':'admin'}).status_code == 400
    unchanged = c.get(url).json()
    assert unchanged['version'] == item['version'] and unchanged['assignee_id'] is None
    assert unchanged['acceptor_id'] == 'alice'
    result = c.post(url+'/reassign', json=body)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved['acceptor_id'] == 'admin' and saved['assignee_id'] == 'bob'
    assert saved['version'] == item['version']+1 and not saved.get('acceptor_blocked')
    assert c.post(url+'/reassign', json=body).status_code == 409
    login('bob')
    submitted = action(c, action(c, saved, 'start'), 'submit', summary='已补齐')
    login('admin')
    assert action(c, submitted, 'accept')['status'] == 'accepted'


def test_downgrade_flags_open_work_until_handover(api_ctx):
    from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
    from test_stage_dispatch import finished
    c, login, factory, _ = api_ctx
    historical,_ = finished(c,login,'development')
    task = action(c, draft(c, collaborator_ids=['bob'], acceptor_id='admin').json(), 'publish')
    with factory() as db:
        db.add(AgentCredential(id='former',user_id='alice',created_by='admin',
                               name='降权前授权',token_hash='fixture'))
        db.flush()
        db.add(TaskLease(task_id=task['id'],credential_id='former',assignee_id='alice',
                         expires_at='2099-12-31T00:00:00+00:00'))
        db.commit()
    downgrade(c)
    archive=c.get(TASKS+'/'+historical['id']).json()
    assert archive['status']=='accepted' and archive['assignee_id']=='alice'
    assert not archive.get('assignment_blocked')
    url = TASKS + '/' + task['id']
    assert c.get(url).json()['assignment_blocked']
    from task_center.core.errors import AppError
    from task_center.integrations.mail import _check_task_notice
    with factory() as db:
        assert not db.get(AgentCredential,'former').active and not db.scalar(select(TaskLease)).active
        note = db.scalar(select(Notification).filter_by(task_id=task['id'],recipient_user_id='alice'))
        with pytest.raises(AppError) as exc:
            _check_task_notice(db,note,db.get(Task,task['id']),db.get(User,'alice'),'publish')
        assert exc.value.code=='MAIL_TASK_STALE'
    assert next(t for t in c.get(TASKS).json() if t['id']==task['id'])['assignment_blocked']
    edited = c.patch(url, json={'expected_version':task['version'], 'title':'保留交接前的工作'}).json()
    denied = c.post(url+'/reassign', json={'expected_version':edited['version'], 'assignee_id':'alice',
        'collaborator_ids':[], 'reason':'移除唯一可办人'})
    assert denied.status_code == 409
    reassigned = action(c, edited, 'reassign', assignee_id='bob', collaborator_ids=[], reason='交接')
    assert not reassigned.get('assignment_blocked')
    with factory() as db:
        assert db.get(Task,task['id']).assignee_id == 'bob'
        assert not db.scalar(select(Notification).where(Notification.task_id==task['id'],
            Notification.recipient_user_id=='alice', Notification.dedupe_key.contains(':reassign:')))
    login('alice')
    assert c.post(url+'/start', json={'expected_version':reassigned['version']}).status_code == 403
    login('bob')
    assert action(c, reassigned,'start')['status']=='in_progress'


def test_paused_project_rechecks_downgraded_assignee_on_resume(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    task = draft(c, acceptor_id='admin').json()
    change_project(c,'paused')
    downgrade(c)
    assert publish(c,task).json()['code'] == 'PROJECT_PAUSED'
    change_project(c,'active')
    assert publish(c,task).json()['code'] == 'ASSIGNMENT_BLOCKED'
    assert_drafts_unchanged(factory, task)
    updated = action(c, task, 'reassign', assignee_id='bob',reason='恢复后人工确认')
    assert publish(c,updated).json()['published']==1
