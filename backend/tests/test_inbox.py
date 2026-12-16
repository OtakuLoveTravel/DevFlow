import pytest
from test_mcp import mcp_db, published_task
from task_center.core.errors import AppError
from task_center.inbox import get_notifications, mark
from task_center.models import ProjectMember
from sqlalchemy import delete


def test_read_revoke(mcp_db):
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        user = mcp_db['alice']
        item = get_notifications(db, user)['items'][0]
        assert item['task_id'] == task['id']
        mark(db, user, item['id'], 'read')
        assert get_notifications(db, user)['items'][0]['read']
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))
        assert not get_notifications(db, user)['items']
        with pytest.raises(AppError):
            mark(db, user, item['id'], 'open')


def test_lifecycle_and_mcp(mcp_db):
    from task_center.entrypoints.mcp.service import issue_credential, dispatch
    from task_center.services import TaskService
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        user, admin = mcp_db['alice'], mcp_db['admin']
        token = issue_credential(db, admin, dict(name='read', user_id='admin', project_ids=['p1'],
                                 scopes=['workbench:read', 'tasks:manage', 'tasks:read']))['token']
        old = get_notifications(db, user, filter='assigned')['items'][0]
        mark(db, user, old['id'], 'later')
        assert not get_notifications(db, user, filter='assigned')['items']
        assert get_notifications(db, user, filter='later')['total'] == 1
        worker = TaskService(db, user)
        active = worker.action(task['id'], 'start', dict(expected_version=task['version']))
        with pytest.raises(AppError):
            mark(db, user, old['id'], 'open')
        db.rollback()
        pending = worker.action(task['id'], 'submit', dict(expected_version=active['version'], summary='ok'))
        assert not get_notifications(db, user, filter="assigned")['items']
        review = dispatch(token, 'get_notifications', {'filter':'review'})['data']
        assert review['total'] == 1
        args = dict(notification_id=review['items'][0]['id'])
        assert dispatch(token, 'get_notifications', args)['data']['items'][0]['version'] == pending['version']
        TaskService(db, admin).action(task['id'], 'reject', dict(expected_version=pending['version'], reason='redo'))
        with pytest.raises(AppError) as exc:
            dispatch(token, 'get_notifications', args)
        assert exc.value.code == 'STALE_NOTIFICATION'
        assert get_notifications(db, user, filter='returned')['total'] == 1
        assert dispatch(token, 'get_notifications', {'filter':'review'})['data']['total'] == 0
        with pytest.raises(AppError):
            dispatch(token, 'list_flow_events', dict(run_id='p2'))
        assert dispatch(token, 'get_schedule_conflicts', {'project_id':'p1'})['data']['tasks']


def test_http(mcp_db):
    from fastapi.testclient import TestClient
    from task_center.main import app
    from test_plugin_pairing import login
    published_task(mcp_db)
    client = TestClient(app)
    url = '/api/v1/feature-03'
    assert client.get(url+'/notifications').status_code == 401
    headers = login(client)
    item = client.get(url+'/notifications').json()['items'][0]
    body = dict(id=item['id'], action='open')
    assert client.post(url+'/notifications', json=body).status_code == 403
    assert client.post(url+'/notifications', json=body, headers=headers).json()['version'] == item['version']
    spec = dict(title='demo', project_id='p1', action='remind')
    assert client.post(url+'/preview', json=spec, headers=headers).json()['matches']
    assert client.post(url+'/rules', json=spec, headers=headers).status_code == 200
    rule = client.get(url+'/rules').json()['items'][0]
    toggle = url+'/rules/'+rule['id']+'?version=1&enabled=false'
    assert client.post(toggle, headers=headers).status_code == 200
    assert client.post(toggle, headers=headers).status_code == 409


def test_unknown_mail_merge_and_cursor(mcp_db):
    from task_center.integrations.records import Notification
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        user = mcp_db['alice']
        for i in range(2):
            db.add(Notification(task_id=task['id'], dedupe_key=str(i), recipient_user_id=user.id,
                                recipient='synthetic', subject='secret', body='secret', status='uncertain'))
        db.commit()
        data = get_notifications(db, user, filter='unknown')
        assert data['total'] == 1 and 'secret' not in str(data)
        first = get_notifications(db, user, limit=1)
        cursor = first['next_cursor']
        assert get_notifications(db, user, cursor, limit=1)['items'][0]['id'] != first['items'][0]['id']
        mark(db, user, first['items'][0]['id'], 'read')
        with pytest.raises(AppError):
            get_notifications(db, user, cursor)


def test_wait_for_accepted_dependency(mcp_db):
    from task_center.models import Task
    prior = published_task(mcp_db, title='prior')
    task = published_task(mcp_db, title='dependent', dependency_ids=[prior['id']])
    with mcp_db['factory']() as db:
        def actions():
            return {(m['kind'], m['next_action']) for m in get_notifications(db, mcp_db['alice'])['items']
                    if m['task_id'] == task['id']}
        assert ('assigned', 'start') not in actions()
        assert ('blocked', 'help') in actions()
        db.get(Task, prior['id']).status = 'accepted'
        db.commit()
        assert ('assigned', 'start') in actions()
        assert ('blocked', 'help') not in actions()


def test_flow_root_waits_for_join(mcp_db):
    from task_center.models import Task
    from task_center.execution_records import FlowRun
    from test_orchestration import template, act
    root = published_task(mcp_db)
    act(mcp_db, root, action='instantiate', target=template(mcp_db))
    with mcp_db['factory']() as db:
        def assigned():
            return {m['task_id'] for m in get_notifications(db, mcp_db['alice'], filter='assigned')['items']}
        ids = db.get(FlowRun, root['id']).children
        assert assigned() == {ids['frontend'],ids['backend']}
        for key in ['frontend','backend','test']:
            db.get(Task, ids[key]).status = 'accepted'
        db.commit()
        assert assigned() == {root['id']}
        db.get(Task, ids['backend']).status = 'in_progress'
        db.commit()
        assert root['id'] not in assigned()


def test_summary_across_pages_excludes_snoozed(mcp_db):
    for title in ('one', 'two'):
        published_task(mcp_db, title=title)
    with mcp_db['factory']() as db:
        user = mcp_db['alice']
        page = get_notifications(db, user, filter='assigned', limit=1)
        assert page['summary'] == {'tasks': 2, 'unread': 2, 'by_kind': {'assigned': 2}}
        first = page['items'][0]['id']
        mark(db, user, first, 'read')
        assert get_notifications(db, user, filter='assigned')['summary']['unread'] == 1
        mark(db, user, first, 'later')
        assert get_notifications(db, user, filter='assigned')['summary']['tasks'] == 1
