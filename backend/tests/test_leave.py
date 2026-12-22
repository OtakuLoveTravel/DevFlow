"""团队可见只包含排期信息。请假不改变项目分工、账号状态或技能排序。"""
from sqlalchemy import delete, select

from task_center.models import AuditEvent, ProjectMember, TeamMember, User
from test_api import api_ctx, make_task

URL = '/api/v1/availability'
VACATION = dict(kind='vacation', start_date='2097-01-30', end_date='2097-02-01', reason='仅供维护人查看')


def test_teammates_without_projects_can_read_but_cannot_change(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    result = client.post(URL, json=VACATION)
    assert result.status_code == 200
    record = result.json()
    assert record['version'] == 1 and record['kind'] == 'vacation' and record['can_manage']
    with factory() as db:
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == 'bob'))
        db.commit()
    login('bob')
    row, = client.get(URL).json()
    assert row['user_name'] == 'alice' and row['kind'] == 'vacation'
    assert not row['can_manage'] and 'reason' not in row
    initial = client.get('/api/v1/bootstrap').json()
    assert initial['projects'] == [] and not any(u['id'] == 'alice' for u in initial['users'])
    day, = initial['leave_periods']
    assert day['user_name'] == 'alice' and 'reason' not in day
    assert client.post(URL, json=dict(VACATION, user_id='alice')).status_code == 403
    path = URL + '/' + row['id']
    assert client.patch(path, json={'expected_version': 1, 'kind': 'leave'}).status_code == 403
    assert client.delete(path+'?expected_version=1').status_code == 403
    with factory() as db:
        db.execute(delete(TeamMember).where(TeamMember.user_id == 'bob'))
        db.commit()
    assert client.get(URL).json() == []
    assert client.get('/api/v1/bootstrap').json()['leave_periods'] == []
    assert client.patch(path, json={'expected_version': 1, 'kind': 'leave'}).status_code == 404
    assert client.delete(path+'?expected_version=1').status_code == 404


def test_maintainers_follow_current_membership_and_version(api_ctx):
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.scalar(select(TeamMember).filter_by(user_id='alice')).role = 'manager'
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == 'bob'))
        db.commit()
    login('alice')
    assert 'bob' in {r['id'] for r in client.get(URL+'/members').json()}
    record = client.post(URL, json=dict(VACATION, user_id='bob')).json()
    path = URL + '/' + record['id']
    assert client.patch(path, json=dict(expected_version=1, user_id='admin')).status_code == 422
    edited = client.patch(path, json=dict(expected_version=1, kind='leave', end_date='2097-01-30')).json()
    assert edited['version'] == 2 and edited['kind'] == 'leave' and edited['reason'] == VACATION['reason']
    assert client.patch(path, json=dict(expected_version=1, kind='vacation')).status_code == 409
    assert client.delete(path+'?expected_version=1').status_code == 409
    with factory() as db:
        db.scalar(select(TeamMember).filter_by(user_id='alice')).role = 'member'
        db.commit()
    assert client.get(URL).json()[0]['can_manage'] is False
    assert client.delete(path+'?expected_version=2').status_code == 403
    login('bob')
    assert client.delete(path+'?expected_version=2').status_code == 200
    assert client.get(URL).json() == []
    with factory() as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.action.like('leave.%'))).all()
        assert [e.action for e in events] == ['leave.create', 'leave.update', 'leave.delete']
        assert VACATION['reason'] not in str([e.details for e in events])


def test_leave_not_an_assignment_rule_and_periods_are_inclusive(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    for invalid in [dict(kind='x'), dict(start_date='2097-02-29'), dict(end_date='2097-01-29'),
                    dict(start_date='20970130'), dict(reason=12), dict(start_date=None)]:
        assert client.post(URL, json={**VACATION, **invalid}).status_code == 422
    data = dict(VACATION, user_id='alice')
    assert client.post(URL, json=data).status_code == 200
    assert client.post(URL, json=data).status_code == 409
    assert client.post(URL, json=dict(user_id='bob', start_date='2097-01-31', end_date='2097-01-31')).json()['kind'] == 'leave'
    for date, active in [('2097-01-30', True), ('2097-02-01', True), ('2097-02-02', False)]:
        choices = client.post('/api/v1/recommendations', json={'project_id': 'project', 'due_date': date}).json()
        member = next(u for u in choices if u['user_id'] == 'alice')
        assert bool(member['leave']) is active
        assert member['score'] == 0 and VACATION['reason'] not in str(choices)
    task = make_task(client)
    published = client.post(f"/api/v1/tasks/{task['id']}/publish", json={'expected_version': 1}).json()
    assert published['assignee_id'] == 'alice'
    with factory() as db:
        assert db.get(User, 'alice').available
