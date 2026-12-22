"""已验收的来源单上直接发布测试工单。"""
import pytest
from sqlalchemy import select

from task_center.models import Task, TaskEvent, TaskLink, User
from test_api import api_ctx
from test_ticket_workflow import TASKS, action, draft


def finished(client, login, kind):
    login('admin')
    task = draft(client, type=kind, acceptance_criteria='导出后所有字段完整', description='内部说明勿转发',
                 fields={'scope': '私有项目材料'}, priority='high', acceptor_id='admin').json()
    task = action(client, task, 'publish')
    login('alice')
    task = action(client, action(client, task, 'start'), 'submit', summary='交付细节勿外传')
    login('admin')
    delivery = client.get(f"{TASKS}/{task['id']}/deliveries").json()[0]
    return action(client, task, 'accept', delivery_id=delivery['id']), delivery


def dispatch(client, source, **data):
    return client.post(f"{TASKS}/{source['id']}/dispatch-test", json={'expected_version': source['version'], **data})


@pytest.mark.parametrize('kind', ['development', 'requirement', 'bug', 'ticket', 'document'])
def test_dispatch_test_from_completed_work_once_per_acceptance(api_ctx, kind):
    client, login, factory, _ = api_ctx
    source, delivery = finished(client, login, kind)
    login('alice')
    url = f"{TASKS}/{source['id']}"
    assert 'dispatch_test' in client.get(url).json()['allowed_actions']
    assert dispatch(client, source, expected_version=source['version']-1).status_code == 409
    posted = dispatch(client, source, assignee_id='bob', due_date='2027-02-03')
    assert posted.status_code == 200, posted.text
    child = posted.json()['ticket']
    assert child['status'] == 'todo' and child['type'] == 'ticket' and child['assignee_id'] == 'bob'
    assert child['title'] == '测试：' + source['title'] and child['fields']['channel'] == '测试'
    assert child['project_id'] == source['project_id'] and child['owner_team_id'] == source['owner_team_id']
    assert child['acceptor_id'] == 'alice' and child['priority'] == 'high' and child['due_date'] == '2027-02-03'
    assert source['acceptance_criteria'] in child['acceptance_criteria']
    assert all(s not in str(child) for s in ('内部说明', '交付细节', '私有项目材料'))
    assert child['source_file_ids'] == child['template_file_ids'] == child['dependency_ids'] == []
    duplicate = dispatch(client, source).json()
    assert duplicate['reused'] is True and duplicate['ticket']['id'] == child['id']
    saved = client.get(url).json()
    assert saved['version'] == source['version'] and saved['status'] == 'accepted'
    assert saved['accepted_at'] == source['accepted_at'] and saved['progress'] == 100
    assert saved['test_ticket_id'] == child['id'] and 'dispatch_test' not in saved['allowed_actions']
    assert any(r['id'] == child['id'] for r in saved['related_tasks'])
    listing, = client.get(TASKS+'?status=accepted').json()
    assert listing['test_dispatched'] and 'dispatch_test' not in listing['allowed_actions']
    with factory() as db:
        assert db.query(TaskLink).count() == 1
        assert len(db.scalars(select(TaskEvent).filter_by(task_id=source['id'], action='dispatch_test')).all()) == 1
    login('bob')
    assert client.get(url).status_code == 404
    assert client.get(f"{TASKS}/{child['id']}").json()['related_tasks'] == []
    assert dispatch(client, source).status_code == 404
    if kind == 'development':
        login('admin')
        returned = action(client, source, 'return_accepted', delivery_id=delivery['id'], reason='增加一项检查')
        login('alice')
        submitted = action(client, returned, 'submit', summary='已复核')
        login('admin')
        new_delivery = client.get(url + '/deliveries').json()[0]
        accepted = action(client, submitted, 'accept', delivery_id=new_delivery['id'])
        assert dispatch(client, accepted).json()['ticket']['id'] != child['id']


def test_dispatch_validates_source_and_tester_atomically(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    pending = draft(client).json()
    assert dispatch(client, pending).status_code == 409
    source, _ = finished(client, login, 'development')
    with factory() as db:
        db.get(User, 'bob').role = 'viewer'
        db.commit()
    for invalid in [dict(assignee_id='unknown'), dict(assignee_id='bob'), dict(project_id='secret'),
                    dict(expected_version=True), dict(assignee_id=['alice']), dict(due_date='invalid')]:
        assert dispatch(client, source, **invalid).status_code in (400, 422)
    with factory() as db:
        assert db.query(Task).count() == 2 and db.query(TaskLink).count() == 0
    login('bob')
    assert dispatch(client, source).status_code == 403
    login('admin')
    ticket = dispatch(client, source).json()['ticket']
    assert ticket['assignee_id'] is None and ticket['status'] == 'todo'
    action(client, ticket, 'cancel', reason='测试版本作废')
    fresh = dispatch(client, source).json()['ticket']
    assert fresh['id'] != ticket['id']
