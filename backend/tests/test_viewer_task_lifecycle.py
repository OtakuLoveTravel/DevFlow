"""只读成员自建任务的默认分工、修改和回收。使用隔离的测试应用和数据库。"""

from io import BytesIO
from zipfile import ZipFile

import pytest
from sqlalchemy import select

from test_api import api_ctx
from test_viewer_role import viewer
from task_center.models import ProjectMember, TaskEvent


def _create(client, **overrides):
    data = dict(title='本人新建', type='ticket', project_id='secret', owner_team_id='other',
                assignee_id='admin', acceptor_id='admin')
    response = client.post('/api/v1/tasks', json={**data, **overrides})
    assert response.status_code == 200, response.text
    draft = response.json()
    return '/api/v1/tasks/' + draft['id'], draft


def _act(client, path, action, task, **extra):
    response = client.post(f'{path}/{action}', json={'expected_version': task['version'], **extra})
    assert response.status_code == 200, response.text
    return response.json()


def _edit_title(client, path, task):
    assert 'edit' in task['allowed_actions']
    response = client.patch(path, json={'expected_version': task['version'], 'title': '更正标题'})
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated['title'] == '更正标题'
    assert updated['assignee_id'] == task['assignee_id']
    assert updated['acceptor_id'] == task['acceptor_id']
    return updated


def test_viewer_default_acceptor_without_project_membership(viewer):
    client, _, factory = viewer
    path, draft = _create(client, acceptor_id=None)
    assert draft['created_by'] == 'reader' and draft['owner_ids'] == ['reader']
    task = _act(client, path, 'publish', draft)
    assert task['acceptor_id'] == 'admin'  # 项目唯一负责人
    _edit_title(client, path, task)
    with factory() as db:
        assert db.scalar(select(ProjectMember).filter_by(user_id='reader')) is None


@pytest.mark.parametrize(('assignment', 'editor'), [
    ('acceptor_id', 'reader'), ('assignee_id', 'reader'), ('acceptor_id', 'admin'),
])
def test_old_assignment_does_not_block_title_edit_after_downgrade(viewer, assignment, editor):
    client, login, _ = viewer
    # 旧组织管理员即使不在项目成员中，也可在发布本人任务时担任执行人或验收人。
    login('admin')
    assert client.patch('/api/v1/users/reader', json={'role': 'admin'}).status_code == 200
    login('reader')
    path, draft = _create(client, **{assignment: 'reader'})
    _act(client, path, 'publish', draft)
    login('admin')
    assert client.patch('/api/v1/users/reader', json={'role': 'viewer'}).status_code == 200
    login(editor)
    task = _edit_title(client, path, client.get(path).json())
    assert task[assignment] == 'reader'
    login('reader')
    assert client.post(path + '/start', json={'expected_version': task['version']}).status_code == 403
    # 对历史分工的兼容不影响新增任务的成员校验。
    rejected = client.post('/api/v1/tasks', json={
        'title': '分工越界', 'project_id': 'secret', 'owner_team_id': 'other', 'type': 'ticket',
        assignment: 'bob',
    })
    assert rejected.status_code == 400 and assignment in rejected.json()['message']


@pytest.mark.parametrize('status', ['todo', 'in_progress', 'paused', 'pending_review'])
def test_viewer_discard_restore_preserves_workflow(viewer, status):
    client, login, factory = viewer
    path, draft = _create(client)
    task = _act(client, path, 'publish', draft)
    if status != 'todo':
        login('admin')
        task = _act(client, path, 'start', task)
        if status == 'paused':
            task = _act(client, path, 'pause', task, reason='等待客户反馈')
        elif status == 'pending_review':
            task = _act(client, path, 'submit', task, summary='请验收本版')
        login('reader')
    assert task['status'] == status
    deliveries = client.get(path + '/deliveries').json()
    deleted = _act(client, path, 'discard_task', task)
    assert deleted['status'] == 'cancelled' and deleted['allowed_actions'] == ['restore_task']
    assert task['id'] not in {t['id'] for t in client.get('/api/v1/tasks').json()}
    assert client.post(path + '/restore_task', json={'expected_version': task['version']}).status_code == 409
    assert client.patch(path, json={'title': '删除中', 'expected_version': deleted['version']}).status_code == 403
    restored = _act(client, path, 'restore_task', deleted)
    assert restored['version'] == task['version'] + 2
    for field in ('id', 'status', 'fields', 'actual_start_at', 'progress', 'plan_versions'):
        assert restored[field] == task[field]
    assert client.get(path + '/deliveries').json() == deliveries
    assert client.post(path + '/restore_task', json={'expected_version': deleted['version']}).status_code in (403, 409)
    _edit_title(client, path, restored)
    with factory() as db:
        actions = list(db.scalars(select(TaskEvent.action).filter_by(task_id=task['id'], actor_id='reader')))
        assert actions.count('discard_task') == actions.count('restore_task') == 1


def test_viewer_cannot_restore_another_creators_task_or_delete_accepted_work(viewer):
    client, login, _ = viewer
    path, draft = _create(client)
    task = _act(client, path, 'publish', draft)
    deleted = _act(client, path, 'discard_task', task)
    login('admin')
    assert client.patch('/api/v1/users/alice', json={'role': 'viewer'}).status_code == 200
    login('alice')
    assert client.get(path).status_code == 404
    assert client.get('/api/v1/tasks/recycled-drafts?include_published=true').json() == []
    assert client.post(path + '/restore_task', json={'expected_version': deleted['version']}).status_code == 404
    login('reader')
    restored = _act(client, path, 'restore_task', deleted)
    login('admin')
    started = _act(client, path, 'start', restored)
    submitted = _act(client, path, 'submit', started, summary='已完成')
    login('reader')
    assert client.post(path + '/accept', json={'expected_version': submitted['version']}).status_code == 403
    login('admin')
    accepted = _act(client, path, 'accept', submitted)
    login('reader')
    assert client.get(path).json()['allowed_actions'] == []
    version = {'expected_version': accepted['version']}
    assert client.post(path + '/discard_task', json=version).status_code == 403
    assert client.patch(path, json={**version, 'title': '已关闭'}).status_code == 403


def test_inactive_project_members_remain_available_for_task_assignment(viewer):
    client, login, _ = viewer
    login('admin')
    for ident in ('alice', 'bob'):
        assert client.patch('/api/v1/users/' + ident, json={'active': False}).status_code == 200
    login('reader')
    path, draft = _create(client, project_id='project', owner_team_id='team', owner_ids=['alice'],
                          collaborator_ids=['bob'], assignee_id='alice', acceptor_id='bob')
    task = _act(client, path, 'publish', draft)
    assert task['assignee_id'] == 'alice' and task['acceptor_id'] == 'bob'
    assert task['owner_ids'] == ['alice'] and task['collaborator_ids'] == ['bob']
    _edit_title(client, path, task)


def test_viewer_mixed_draft_selection_stays_unchanged(viewer):
    client, login, _ = viewer
    own_path, own = _create(client)
    login('admin')
    other_path, other = _create(client, title='其他人新建')
    login('reader')
    items = [{'id': row['id'], 'expected_version': row['version']} for row in (own, other)]
    for route, data in [('batch-publish', {}), ('batch-drafts', {'action': 'discard'})]:
        response = client.post('/api/v1/tasks/' + route, json={**data, 'tasks': items})
        assert response.status_code == 403
        for path, before in [(own_path, own), (other_path, other)]:
            current = client.get(path).json()
            assert current['status'] == 'draft' and current['version'] == before['version']


def test_viewer_cannot_attach_unshared_source_to_own_draft(viewer):
    client, login, _ = viewer
    login('admin')
    path, original = _create(client)
    upload = client.post('/api/v1/files', files={'file': ('private.txt', b'private')},
                         data={'task_id': original['id'], 'kind': 'source'})
    assert upload.status_code == 200
    file_id = upload.json()['id']
    login('reader')
    assert client.get(path).json()['source_file_ids'] == []
    assert client.get('/api/v1/files', params={'task_id': original['id']}).json() == []
    assert client.get(f'/api/v1/files/{file_id}/download').status_code == 404
    own_path, own = _create(client)
    result = client.patch(own_path, json={'expected_version': own['version'], 'source_file_ids': [file_id]})
    assert result.status_code == 400
    current = client.get(own_path).json()
    assert current['source_file_ids'] == [] and current['version'] == own['version']


@pytest.mark.parametrize('view', ['preview', 'snapshot', 'excel', 'stage'])
def test_viewer_personal_report_hides_unshared_source_metadata(viewer, view):
    client, login, _ = viewer
    login('admin')
    path, draft = _create(client, project_id='project', owner_team_id='team',
                          start_date='2026-12-08', due_date='2026-12-09')
    upload = client.post('/api/v1/files', files={'file': ('for_author_only.txt', b'private source')},
                         data={'task_id': draft['id'], 'kind': 'source'})
    assert upload.status_code == 200
    source = upload.json()
    shared = client.post('/api/v1/files', files={'file': ('shared_note.txt', b'shared source')},
                         data={'task_id': draft['id'], 'kind': 'source', 'shared': 'true'})
    assert shared.status_code == 200
    visible = shared.json()
    _act(client, path, 'publish', draft)
    assert client.post(path + '/worklogs', json={'work_date': '2026-12-08', 'minutes': 20}).status_code == 200
    params = {'week_start': '2026-12-07', 'team_id': 'team', 'user_id': 'admin'}
    base = '/api/v1/reports/personal'
    if view != 'preview':
        params['snapshot_id'] = client.post(base + '/generate', json=params).json()['snapshot_id']
    original = client.get(base, params=params)
    protected = [source['filename'], source['id'], source['sha256']]
    assert all(value in original.text for value in protected)

    login('reader')
    assert client.get(path).json()['source_file_ids'] == [visible['id']]
    assert client.get(f"/api/v1/files/{source['id']}/download").status_code == 404
    if view == 'stage':
        response = client.get('/api/v1/reports/stage', params={
            **params, 'cadence': 'weekly', 'report_type': 'personal', 'date': '2026-12-08',
        })
    else:
        response = client.get(base + ('/export' if view == 'excel' else ''), params=params)
    assert response.status_code == 200
    if view == 'excel':
        with ZipFile(BytesIO(response.content)) as workbook:
            body = ' '.join(workbook.read(name).decode('utf-8')
                            for name in workbook.namelist() if name.endswith('.xml'))
    else:
        body = response.text
    assert not any(value in body for value in protected)
    if view != 'stage':  # 阶段报告只提供总结和任务正文，无附件索引。
        assert visible['filename'] in body and visible['id'] in body

    # 只读成员查看旧报告不会改写保存版本，上传人仍可看到自己的附件索引。
    login('admin')
    original_after = client.get(base, params=params)
    assert all(value in original_after.text for value in protected)
