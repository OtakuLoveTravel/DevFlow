"""R03。发布读取提交时的项目状态。所有样例仅使用临时库。"""
import pytest
from sqlalchemy import select, func

from task_center.core.errors import AppError
from task_center.integrations.records import Notification
from task_center.models import Project, ProjectTeam, Task, TaskEvent, PlanVersion, User
from test_api import api_ctx, make_task
from test_batch_publish import publish, assert_drafts_unchanged
from test_stage_dispatch import finished, transfer
from test_ticket_workflow import TASKS, draft
from test_workbook_import import database, importer, workbook


def change_project(client, status):
    result = client.patch('/api/v1/projects/project', json={'status': status})
    assert result.status_code == 200, result.text


def test_paused_entry_points_and_manual_recovery(api_ctx):
    client, login, factory, _ = api_ctx
    req, _ = finished(client, login, 'requirement')
    original = make_task(client)
    change_project(client, 'paused')
    url = TASKS + '/' + original['id']
    paused = client.get(url).json()
    assert 'publish' not in paused['allowed_actions'] and 'edit' in paused['allowed_actions']
    assert draft(client, title='预排下周复测').json()['status'] == 'draft'
    body = {'expected_version': original['version']}
    for response in (client.post(url + '/publish', json=body), publish(client, original),
                     transfer(client, req, 'development'), client.post(TASKS + '/add-todo', json={
                         'project_id': 'project', 'request_id': 'rule03-add-todo', 'title': '复测排期'})):
        assert response.status_code == 409 and response.json()['code'] == 'PROJECT_PAUSED'
    change_project(client, 'active')
    restored = client.get(url).json()
    assert restored['status'] == 'draft' and restored['version'] == original['version']
    assert 'publish' in restored['allowed_actions']
    assert client.post(url + '/publish', json=body).status_code == 200
    assert client.post(url + '/publish', json=body).json()['code'] == 'INVALID_TRANSITION'
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Task)) == 3
        assert db.get(Task, req['id']).status == 'accepted'
        for model in (TaskEvent, PlanVersion):
            query = select(func.count()).select_from(model).where(model.task_id == original['id'])
            if model is TaskEvent:
                query = query.where(TaskEvent.action == 'publish')
            assert db.scalar(query) == 1
        assert db.scalar(select(func.count()).select_from(Notification).where(
            Notification.task_id == original['id'])) == 1


@pytest.mark.parametrize('legacy', [False, True])
def test_pause_after_selection_rolls_back_entire_mixed_batch(api_ctx, legacy):
    c, login, factory, _ = api_ctx
    login('admin')
    with factory() as db:
        db.add(ProjectTeam(project_id='secret', team_id='team'))
        db.commit()
    first = draft(c, project_id='secret', assignee_id=None, acceptor_id='admin').json()
    tasks = [first, make_task(c), make_task(c)]
    change_project(c, 'paused')
    if legacy:
        response = c.post('/api/v1/drafts/publish', json={
            'task_ids': [t['id'] for t in tasks],
            'versions': {t['id']: t['version']+int(t!=first) for t in tasks}})
        assert response.status_code == 200 and not any(r['ok'] for r in response.json())
        assert response.json()[1]['code'] == 'PROJECT_PAUSED'
    else:
        assert publish(c, *tasks).status_code == 409
    assert_drafts_unchanged(factory, *tasks)
    assert publish(c, first).json()['published'] == 1


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('block', ['PROJECT_PAUSED', 'ASSIGNMENT_BLOCKED'])
def test_assistant_retry_keeps_only_previous_publications(api_ctx, reverse, block):
    from test_ticket_workflow import action
    c, login, factory, _ = api_ctx
    login('admin')
    with factory() as db:
        db.add(ProjectTeam(project_id='secret',team_id='team'))
        db.commit()
    prior = action(c, make_task(c), 'publish')
    first = draft(c, project_id='secret', assignee_id=None, acceptor_id='admin').json()
    blocked = make_task(c)
    if block == 'PROJECT_PAUSED':
        change_project(c, 'paused')
    else:
        assert c.patch('/api/v1/users/alice', json={'role':'viewer'}).status_code == 200
    ids = [prior['id'], first['id'], first['id'], blocked['id'], prior['id'], 'missing']
    if reverse:
        ids.reverse()
    response = c.post('/api/v1/drafts/publish', json={'task_ids':ids, 'versions':{
        first['id']:first['version'], prior['id']:prior['version']-1, blocked['id']:blocked['version']+1}})
    assert response.status_code == 200
    assert [r['task_id'] for r in response.json()] == ids
    for row in response.json():
        if row['task_id'] == prior['id']:
            assert row['ok'] and row['already_published'] and row['task']['version'] == prior['version']
        elif row['task_id'] == 'missing':
            assert not row['ok'] and 'task' not in row
        else:
            assert not row['ok'] and row['code'] == block and 'task' not in row
    with factory() as db:
        assert all(db.get(Task,t['id']).status == 'draft' for t in (first,blocked))
        assert list(db.scalars(select(TaskEvent.task_id).where(TaskEvent.action=='publish'))) == [prior['id']]
        assert list(db.scalars(select(PlanVersion.task_id))) == [prior['id']]
        assert list(db.scalars(select(Notification.task_id))) == [prior['id']]


def test_assistant_retry_does_not_reveal_inaccessible_task(api_ctx):
    from test_ticket_workflow import action
    c, login, factory, _ = api_ctx
    login('admin')
    with factory() as db:
        db.add(ProjectTeam(project_id='secret',team_id='team'))
        db.commit()
    secret = action(c, draft(c, project_id='secret', assignee_id=None, acceptor_id='admin').json(), 'publish')
    login('bob')
    mine = draft(c, assignee_id='bob', acceptor_id='bob').json()
    login('admin')
    change_project(c, 'paused')
    login('bob')
    reply = c.post('/api/v1/drafts/publish',json={'task_ids':[mine['id'],secret['id']]})
    blocked, hidden = reply.json()
    assert blocked['code'] == 'PROJECT_PAUSED'
    assert hidden['code'] == 'NOT_FOUND' and 'task' not in hidden and 'already_published' not in hidden


def test_assistant_non_paused_row_conflict_preserves_other_success(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    first, second = make_task(c), make_task(c)
    reply = c.post('/api/v1/drafts/publish', json={
        'task_ids':[first['id'],second['id']],
        'versions':{first['id']:first['version'],second['id']:second['version']+1}})
    a, b = reply.json()
    assert a['ok'] and b['code']=='VERSION_CONFLICT'
    with factory() as db:
        assert db.get(Task, first['id']).status == 'todo'
        assert db.get(Task, second['id']).status == 'draft'


def test_restore_keeps_original_dates_and_does_not_restart_lease(api_ctx):
    from task_center.entrypoints.mcp.models import TaskLease
    from task_center.integrations.reporting import summary
    from task_center.core.security import principal_for_user
    c,login,factory,_ = api_ctx
    login('admin')
    plan = draft(c,due_date='2025-12-01').json()
    existing = publish(c,make_task(c)).json()['tasks'][0]
    with factory() as db:
        db.add(TaskLease(task_id=existing['id'],credential_id='fixture',assignee_id='alice',
                         expires_at='2099-12-31T00:00:00+00:00'))
        db.commit()
    for status,count in [('paused',0),('active',1)]:
        change_project(c,status)
        with factory() as db:
            actor=principal_for_user(db.get(User,'admin'))
            assert summary(db,actor)['totals']['effective']==count
            assert db.get(Task,plan['id']).due_date=='2025-12-01'
            assert db.get(Task,existing['id']).status=='todo'
            assert not db.scalar(select(TaskLease)).active
            assert not db.scalar(select(Notification).filter_by(task_id=plan['id']))
    corrected=c.patch(TASKS+'/'+plan['id'],json={
        'expected_version':plan['version'],'due_date':'2099-12-01'}).json()
    assert publish(c,corrected).json()['published']==1


def test_paused_workbook_import_preserves_archive_only(tmp_path):
    mod = importer()
    parsed = mod.parse_workbook(workbook(tmp_path))
    db, actor = database(tmp_path)
    db.add(Project(id='p', name='产品A', status='paused'))
    db.commit()
    row = parsed['records'][1]['normalized']
    row['status'] = 'todo'
    with pytest.raises(AppError) as failure:
        mod.apply_workbook(db, actor, parsed, tmp_path / 'volume')
    assert failure.value.code == 'PROJECT_PAUSED'
    assert not db.scalar(select(Task))
    row['status'] = 'paused'
    assert len(mod.apply_workbook(db, actor, parsed, tmp_path / 'volume')['created_task_ids']) == 2
    db.close()
