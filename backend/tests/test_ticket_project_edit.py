import pytest
from sqlalchemy import select

from test_api import api_ctx
from task_center.models import Customer, ProjectMember, ProjectTeam, TaskEvent


def publish(client, **fields):
    response = client.post('/api/v1/tasks', json={
        'title': '更正任务归属', 'type': 'ticket', 'project_id': 'project',
        'owner_team_id': 'team', 'assignee_id': 'alice', **fields,
    })
    assert response.status_code == 200, response.text
    draft = response.json()
    path = '/api/v1/tasks/' + draft['id']
    response = client.post(path + '/publish', json={'expected_version': draft['version']})
    assert response.status_code == 200, response.text
    return path, response.json()


def grant_target(factory, *members):
    with factory() as db:
        db.add(ProjectTeam(project_id='secret', team_id='team'))
        db.add(Customer(id='new', name='新客户'))
        db.add_all(ProjectMember(project_id='secret', user_id=uid) for uid in members)
        db.commit()


@pytest.mark.parametrize('task_type', ['ticket', 'development', 'bug', 'requirement', 'document'])
def test_edit_published_project_and_customer(api_ctx, task_type):
    client, login, factory, _ = api_ctx
    login('alice')
    path, task = publish(client, type=task_type)
    if task_type == 'development':
        started = client.post(path + '/start', json={'expected_version': task['version']})
        assert started.status_code == 200, started.text
        task = started.json()
        assert task['status'] == 'in_progress'
    grant_target(factory, 'alice')
    patch = {'expected_version': task['version'], 'project_id': 'secret', 'customer_id': 'new'}
    response = client.patch(path, json=patch)
    assert response.status_code == 200, response.text
    updated = client.get(path).json()
    assert updated['project_id'] == 'secret' and updated['customer_id'] == 'new'
    assert updated['version'] == task['version'] + 1
    for key in ('id', 'number', 'type', 'status', 'progress', 'actual_start_at', 'owner_ids', 'assignee_id', 'acceptor_id'):
        assert updated[key] == task[key]
    with factory() as db:
        event = db.scalar(select(TaskEvent).filter_by(task_id=task['id'], action='edit'))
        assert set(event.details['changed_fields']) == {'project_id', 'customer_id'}
    assert client.patch(path, json=patch).status_code == 409
    cleared = client.patch(path, json={'expected_version': updated['version'], 'customer_id': None})
    assert cleared.json()['customer_id'] is None and cleared.json()['project_id'] == 'secret'


def test_move_requires_project_access_and_valid_assignments(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    path, task = publish(client, collaborator_ids=['bob'])
    patch = {'expected_version': task['version'], 'project_id': 'secret'}
    assert client.patch(path, json=patch).status_code == 403
    grant_target(factory, 'alice')
    response = client.patch(path, json={**patch, 'customer_id': 'new'})
    assert response.json()['code'] == 'VALIDATION_ERROR'
    unchanged = client.get(path).json()
    assert unchanged['version'] == task['version'] and unchanged['customer_id'] is None
    assert unchanged['project_id'] == 'project'


def test_move_does_not_split_dependencies(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    grant_target(factory, 'alice')
    first = publish(client)
    second = publish(client, type='bug', dependency_ids=[first[1]['id']])
    for path, task in (first, second):
        response = client.patch(path, json={'expected_version': task['version'], 'project_id': 'secret'})
        assert response.json()['code'] == 'VALIDATION_ERROR'
        assert client.get(path).json()['project_id'] == 'project'


def test_project_only_change_revokes_execution_and_preserves_customer(api_ctx):
    from task_center.entrypoints.mcp.models import AgentCredential, TaskLease

    client, login, factory, _ = api_ctx
    login('admin')
    grant_target(factory, 'alice')
    path, task = publish(client, customer_id='new')
    confirmed = client.post(path + '/set_ai_execution', json={
        'expected_version': task['version'], 'ai_execution_confirmed': True,
        'ai_instructions': '只处理原项目',
    }).json()
    assert confirmed['ai_execution_confirmed']
    with factory() as db:
        db.add(AgentCredential(id='agent', name='测试', user_id='alice', created_by='admin', token_hash='stub'))
        db.flush()
        db.add(TaskLease(id='lease', task_id=task['id'], credential_id='agent', assignee_id='alice',
                         expires_at='2099-01-01T00:00:00+00:00'))
        db.commit()
    updated = client.patch(path, json={'expected_version': confirmed['version'], 'project_id': 'secret'}).json()
    assert updated['customer_id'] == 'new' and not updated['ai_execution_confirmed']
    with factory() as db:
        assert not db.get(TaskLease, 'lease').active
