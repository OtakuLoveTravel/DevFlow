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
        assert review['items'][0]['url'].endswith('?delivery=' + review['items'][0]['delivery_id'])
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


def test_returned_work_waits_for_reopened_dependency_and_recovers(mcp_db):
    from task_center.services import TaskService
    prior = published_task(mcp_db, title='先验收')
    child = published_task(mcp_db, title='下游返工', dependency_ids=[prior['id']])
    with mcp_db['factory']() as db:
        manager, worker = (TaskService(db, mcp_db[name]) for name in ('admin', 'alice'))

        def act(service, row, action, **data):
            return service.action(row['id'], action, dict(expected_version=row['version'], **data))

        def items():
            return {(row['kind'], row['next_action']) for row in get_notifications(db, worker.actor)['items']
                    if row['task_id'] == child['id']}

        prior = act(worker, act(worker, prior, 'start'), 'submit', summary='完成前置')
        prior = act(manager, prior, 'accept')
        child = act(worker, act(worker, child, 'start'), 'submit', summary='完成下游')
        child = act(manager, child, 'reject', reason='补材料')
        assert ('returned','submit') in items()
        from task_center.core.security import Principal
        viewer = Principal(worker.actor.id, 'viewer', '只读')
        assert not get_notifications(db, viewer, filter='returned')['items']
        prior = act(manager, prior, 'return_accepted', reason='前置需修正',
                    delivery_id=manager.list_deliveries(prior['id'])[0]['id'])
        assert ('blocked','help') in items() and ('returned','submit') not in items()
        assert worker.get_task(child['id'])['return_reason'] == '补材料'
        with pytest.raises(AppError) as error:
            act(worker, child, 'submit', summary='过早送验')
        assert error.value.code == 'DEPENDENCY_BLOCKED'
        db.rollback()
        act(manager, act(worker, prior, 'submit', summary='已修正'), 'accept')
        assert ('returned','submit') in items() and ('blocked','help') not in items()
        assert act(worker, child, 'submit', summary='补齐材料')['status'] == 'pending_review'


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


def test_unknown_delivery_merged_across_mail_and_channel(mcp_db):
    from task_center.integrations.records import Notification
    from task_center.records03 import Rule, RuleRun
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        user = mcp_db['alice']
        db.add(Notification(task_id=task['id'], dedupe_key='example', recipient_user_id=user.id,
                            recipient='synthetic', subject='secret', body='secret', status='uncertain'))
        db.add(Rule(id='test-rule', owner=user.id, spec={'project_id':'p1'}))
        db.add(RuleRun(rule_id='test-rule', slot='day', tasks={task['id']:task['version']}, status='unknown'))
        db.commit()
        item, = get_notifications(db, user, filter='unknown')['items']
        assert item['sources'] == ['mail', 'channel']
        mark(db, user, item['id'], 'read')
        db.add(Notification(task_id=task['id'], dedupe_key='new-mail', recipient_user_id=user.id,
                            recipient='synthetic', subject='secret', body='secret', status='uncertain'))
        db.commit()
        updated, = get_notifications(db, user, filter='unknown')['items']
        assert not updated['read'] and updated['id'] != item['id']
        assert 'secret' not in str(updated)


def test_task_grouped_pagination_keeps_business_actions_independent(mcp_db):
    from task_center.models import Task
    for title in ('one', 'two'):
        published_task(mcp_db, title=title)
    with mcp_db['factory']() as db:
        for task in db.query(Task):
            task.start_date, task.due_date = '2020-02-01', '2020-02-03'
        db.commit()
        user = mcp_db['alice']
        first = get_notifications(db, user, limit=1, group_tasks=True)
        assert first['summary']['tasks'] == 2 and first['total'] == 4
        assert {m['kind'] for m in first['items']} == {'assigned', 'due'}
        same, other = first['items']
        assert same['task_id'] == other['task_id']
        second = get_notifications(db, user, cursor=first['next_cursor'], limit=1, group_tasks=True)
        assert len(second['items']) == 2 and not second['next_cursor']
        assert same['task_id'] not in {m['task_id'] for m in second['items']}
        with pytest.raises(AppError):
            get_notifications(db, user, cursor=first['next_cursor'], limit=1)
        assert mark(db, user, same['id'], 'open')['id'] == same['id']
        assert get_notifications(db, user)['summary']['unread'] == 4
        mark(db, user, same['id'], 'read')
        assert get_notifications(db, user)['summary']['unread'] == 3
        mark(db, user, same['id'], 'later')
        assert get_notifications(db, user, group_tasks=True)['summary']['tasks'] == 2
        assert [m['id'] for m in get_notifications(db, user, filter='later')['items']] == [same['id']]


def test_ungrouped_messages_cannot_collide_with_task_ids(mcp_db, monkeypatch):
    from task_center import inbox
    rows = [dict(id=ident, task_id=tid, kind='reminder', read=False, later=False)
            for ident, tid in [('a',None), ('b','a'), ('c',''), ('d','a')]]
    monkeypatch.setattr(inbox, '_items', lambda *args: rows)
    first = get_notifications(None, mcp_db['alice'], group_tasks=True, limit=2)
    assert [r['id'] for r in first['items']] == ['a','b','d']
    assert first['summary']['tasks'] == 1 and first['total'] == 4


def test_review_opens_only_current_delivery_and_expires_after_accept(mcp_db):
    from task_center.services import TaskService
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        alice, admin = mcp_db['alice'], mcp_db['admin']
        worker, reviewer = TaskService(db, alice), TaskService(db, admin)
        key = task['id']
        active = worker.action(key, 'start', {'expected_version':task['version']})
        first = worker.action(key, 'submit', {'expected_version':active['version'], 'summary':'draft output'})
        old, = get_notifications(db, admin, filter='review')['items']
        assert old['delivery_version'] == 1
        from task_center.core.security import Principal
        outsider = Principal('bob','member','Other project')
        assert not get_notifications(db, outsider, filter='review')['items']
        with pytest.raises(AppError) as denied:
            mark(db, outsider, old['id'], 'open')
        assert denied.value.code == 'STALE_NOTIFICATION'
        db.rollback()
        returned = reviewer.action(key, 'reject', {'expected_version':first['version'], 'reason':'redo'})
        pending = worker.action(key, 'submit', {'expected_version':returned['version'], 'summary':'revised output'})
        with pytest.raises(AppError) as exc:
            mark(db, admin, old['id'], 'open')
        assert exc.value.code == 'STALE_NOTIFICATION'
        db.rollback()
        current, = get_notifications(db, admin, filter='review')['items']
        row = mark(db, admin, current['id'], 'open')
        latest = reviewer.list_deliveries(key)[0]
        assert row['delivery_id'] == latest['id'] != old['delivery_id']
        assert row['delivery_version'] == 2 and row['version'] == pending['version']
        assert row['url'] == f"/tasks/{key}?delivery={latest['id']}"
        assert not row['read']
        reviewer.action(key, 'accept', {'expected_version':pending['version'], 'delivery_id':row['delivery_id']})
        assert not get_notifications(db, admin, filter='review')['items']
        with pytest.raises(AppError) as exc:
            mark(db, admin, current['id'], 'open')
        assert exc.value.code == 'STALE_NOTIFICATION'


def test_review_without_actual_delivery_keeps_task_link(mcp_db):
    from task_center.models import ARCHIVED_DELIVERY, Delivery, Task
    key = published_task(mcp_db)['id']
    with mcp_db['factory']() as db:
        task = db.get(Task, key)
        task.status = 'pending_review'
        task.source_status = '待验收'
        db.commit()
        for archived in (False,True):
            if archived:
                db.add(Delivery(task_id=key, version=1, summary=ARCHIVED_DELIVERY, created_by='alice'))
                db.commit()
            row, = get_notifications(db, mcp_db['admin'], filter='review')['items']
            assert row['url'] == '/tasks/' + key
            assert 'delivery_id' not in row and 'delivery_version' not in row
