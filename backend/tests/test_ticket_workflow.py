from io import BytesIO

from docx import Document
from openpyxl import load_workbook
from sqlalchemy import event
from task_center.services import TaskService
from test_api import api_ctx, make_task
from task_center.core.security import principal_for_user
from task_center.integrations.records import Conversation
from task_center.integrations.staging import stage_one
from task_center.models import Task, User

TASKS = '/api/v1/tasks'


def draft(client, **values):
    return client.post(TASKS, json={
        'project_id': 'project', 'owner_team_id': 'team', 'title': '导出缺列',
        'type': 'ticket', 'assignee_id': 'alice', 'acceptor_id': 'bob', **values,
    })


def action(client, task, name, **payload):
    result = client.post(f"{TASKS}/{task['id']}/{name}", json={'expected_version': task['version'], **payload})
    assert result.status_code == 200, result.text
    return result.json()


def test_ticket_template_assistant_and_exports(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    fields = {'channel': '现场反馈', 'symptom': '导出文件缺列', 'impact': '无法核对', 'expected_reply': '补发文件'}
    template = client.post('/api/v1/templates', json={'name': '客户问题', 'type': 'ticket', 'fields': fields})
    assert template.status_code == 200, template.text
    with factory() as db:
        conversation = Conversation(owner_id='admin', project_id='project', owner_team_id='team')
        db.add(conversation)
        db.flush()
        staged = stage_one(db, principal_for_user(db.get(User, 'admin')), conversation, None, 'ticket-example',
                           {'title': '客户提问', 'type': 'ticket', 'fields': fields})
        assert staged['staged'] and db.query(Task).count() == 0
        db.commit()
    result = client.post('/api/v1/drafts/confirm', json={'draft_ids': [staged['id']], 'versions': {staged['id']: staged['version']}})
    task = result.json()[0]['task']
    assert task['status'] == 'draft' and task['fields'] == fields
    make_task(client)
    assert [t['id'] for t in client.get(TASKS, params={'type': 'ticket'}).json()] == [task['id']]
    for fmt in ('xlsx', 'docx'):
        result = client.get('/api/v1/exports', params={'format': fmt, 'task_id': task['id']})
        assert result.status_code == 200, result.text
        stream = BytesIO(result.content)
        if fmt == 'xlsx':
            sheet = load_workbook(stream)['任务明细']
            assert sheet['C2'].value == '工单'
            assert '现场反馈' in str(list(sheet.values)[1])
        else:
            paragraphs = '\n'.join(p.text for p in Document(stream).paragraphs)
            assert '类型：工单' in paragraphs and '现场反馈' in paragraphs


def test_related_draft_is_bidirectional_private_and_not_a_dependency(api_ctx):
    client, login, _, _ = api_ctx
    login('admin')
    original = make_task(client)
    private = client.post('/api/v1/files', files={'file': ('secret.txt', b'private')},
                          data={'kind': 'source', 'task_id': original['id']}).json()
    original = action(client, original, 'publish')
    result = draft(client, type='bug', title='修复导出', related_task_id=original['id'], assignee_id='bob')
    assert result.status_code == 200, result.text
    child = result.json()
    assert child['dependency_ids'] == [] and child['source_file_ids'] == []
    def links(task):
        return client.get(f"{TASKS}/{task['id']}").json()['related_tasks']
    assert [r['id'] for r in links(original)] == [child['id']]
    assert [r['id'] for r in links(child)] == [original['id']]
    assert private['id'] not in str(links(child))
    login('alice')
    assert links(original) == []
    login('admin')
    child = action(client, child, 'publish')
    login('bob')
    assert links(child) == []
    assert client.get(f"/api/v1/files/{private['id']}/download").status_code == 404
    assert action(client, child, 'start')['status'] == 'in_progress'
    login('admin')
    assert client.get(f"{TASKS}/{original['id']}").json()['status'] == 'todo'


def test_link_rejects_hidden_task_or_other_project_without_partial_draft(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    private = make_task(client)
    login('alice')
    assert draft(client, type='bug', related_task_id=private['id']).status_code == 404
    assert draft(client, type='bug', related_task_id='unknown').status_code == 404
    with factory() as db:
        db.get(Task, private['id']).project_id = 'secret'
        db.commit()
    login('admin')
    assert draft(client, type='bug', related_task_id=private['id']).status_code in (400, 404)
    with factory() as db:
        assert db.query(Task).count() == 1


def test_ticket_requires_file_and_current_delivery_review(api_ctx):
    client, login, _, _ = api_ctx
    login('alice')
    created = draft(client, require_file=True)
    assert created.status_code == 200, created.text
    task = action(client, action(client, created.json(), 'publish'), 'start')
    url = f"{TASKS}/{task['id']}"
    missing = client.post(url + '/submit', json={'expected_version': task['version'], 'summary': '已处理'})
    assert missing.json()['code'] == 'REQUIRED_FILE_MISSING'
    for version in (1, 2):
        output = client.post('/api/v1/files', files={'file': (f'reply-{version}.txt', b'reply')},
                             data={'task_id': task['id'], 'kind': 'output'}).json()
        task = action(client, task, 'submit', summary=f'回复 {version}', file_ids=[output['id']])
        login('bob')
        deliveries = client.get(url + '/deliveries').json()
        if version == 1:
            blank = client.post(url + '/reject', json={'expected_version': task['version'], 'reason': '   '})
            assert blank.status_code == 400
            task = action(client, task, 'reject', reason='缺少核对记录', delivery_id=deliveries[0]['id'])
            login('alice')
    latest, previous = deliveries
    assert previous['reviews'][0]['reason'] == '缺少核对记录'
    assert latest['file_ids'] != previous['file_ids']
    stale = client.post(url + '/accept', json={'expected_version': task['version'], 'delivery_id': previous['id']})
    assert stale.status_code == 409
    stale_number = client.post(url + '/accept', json={'expected_version': task['version'], 'delivery_version': 1})
    assert stale_number.status_code == 409
    assert action(client, task, 'accept', delivery_id=latest['id'])['status'] == 'accepted'


def test_related_visibility_query_count_does_not_grow_per_link(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    task = action(client, make_task(client), 'publish')

    def read_links():
        with factory() as db:
            service = TaskService(db, principal_for_user(db.get(User, 'alice')))
            calls = []
            event.listen(db.connection(), 'before_cursor_execute', lambda *args: calls.append(args[2]))
            links = service.related_tasks(task['id'])
            return len(links), len(calls)

    def link():
        child = draft(client, type='bug', related_task_id=task['id']).json()
        action(client, child, 'publish')

    link()
    total, first = read_links()
    assert total == 1
    for _ in range(6):
        link()
    total, second = read_links()
    assert total == 7
    assert second == first


def _source_task(ident, project='project', executor='alice'):
    return Task(id=ident, number=ident, title=ident, status='todo', project_id=project,
                owner_team_id='team', assignee_id=executor, created_by='admin',
                created_at='2026-12-14T02:00:00+00:00')


def test_source_file_queries_are_batched_for_lists_and_daily_reports(api_ctx):
    from task_center.integrations.daily_reporting import DailyScope
    from task_center.models import File, TaskFile

    _, _, factory, _ = api_ctx

    def measure(count):
        with factory() as db:
            actor = principal_for_user(db.get(User, 'alice'))
            queries = []
            event.listen(db.connection(), 'before_cursor_execute', lambda *args: queries.append(args[2]))
            rows = TaskService(db, actor).list_tasks()
            assert len(rows) == count
            for row in rows:
                assert set(row['source_file_ids']) == {'direct-' + row['id'], 'linked-' + row['id']}
            listing = len(queries)
            queries.clear()
            report = DailyScope(db, actor, 'team', 'personal', 'alice').report('2026-12-14')
            assert len(report['tasks']) == count
            assert all('source_file_ids' not in item for item in report['tasks'])
            return listing, len(queries)

    for start, stop in ((0, 1), (1, 50)):
        with factory() as db:
            for n in range(start, stop):
                ident = f'task-{n}'
                db.add(_source_task(ident))
                db.add(File(id='direct-' + ident, task_id=ident, kind='source', shared=True, created_by='admin'))
                db.add(File(id='linked-' + ident, kind='source', created_by='admin'))
                db.add(TaskFile(task_id=ident, file_id='linked-' + ident, shared=True))
            db.commit()
        if stop == 1:
            baseline = measure(1)
    assert measure(50) == baseline


def test_source_cache_respects_hidden_projects_and_sharing_outside_filter(api_ctx):
    from task_center.models import File, ProjectMember, TaskCollaborator, TaskFile

    _, _, factory, _ = api_ctx
    with factory() as db:
        db.add_all([_source_task('main'), _source_task('other', executor='bob'),
                    _source_task('hidden', project='secret')])
        for file_id in ('private', 'via-other', 'via-hidden'):
            db.add(File(id=file_id, task_id='main', kind='source', shared=False, created_by='admin'))
        db.add(TaskFile(task_id='other', file_id='via-other', shared=True))
        db.add(TaskFile(task_id='hidden', file_id='via-hidden', shared=True))
        db.add(File(id='hidden-source', task_id='hidden', kind='source', shared=True, created_by='admin'))
        db.commit()

        def sources(user, title):
            service = TaskService(db, principal_for_user(db.get(User, user)))
            listed = service.list_tasks({'q': title})
            assert [row['id'] for row in listed] == [title]
            result = set(listed[0]['source_file_ids'])
            assert result == set(service.get_task(title)['source_file_ids'])
            return result

        assert sources('alice', 'main') == set()
        assert sources('admin', 'hidden') == {'via-hidden'}
        db.add(TaskCollaborator(task_id='other', user_id='alice'))
        db.commit()
        assert sources('alice', 'main') == {'via-other'}
        db.add(ProjectMember(project_id='secret', user_id='alice'))
        db.commit()
        assert sources('alice', 'main') == {'via-other', 'via-hidden'}
        db.query(ProjectMember).filter_by(project_id='secret', user_id='alice').delete()
        db.query(TaskFile).filter_by(task_id='other').update({'shared': False})
        db.commit()
        assert sources('alice', 'main') == set()
