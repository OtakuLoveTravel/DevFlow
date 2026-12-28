"""从无客户的空项目开始，用本人身份做完第一张任务。"""
from datetime import timedelta

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import Project, ProjectMember, ProjectTeam, Task, TaskEvent, TaskReview, Team, TeamMember, User
from task_center.services import TaskService
from task_center.today_plan import Receipt, today
from test_api import api_ctx
from test_ticket_workflow import TASKS, action, draft


ADD = TASKS + '/add-todo'
PLAN = '/api/v1/today/plan'
FIRST = '/api/v1/projects/first'


def empty_workspace(factory, keep_team=False):
    # 仅作用于 api_ctx 的内存外临时 SQLite 测试文件。
    with factory() as db:
        for model in (ProjectTeam, ProjectMember, Project):
            db.query(model).delete()
        if not keep_team:
            db.query(TeamMember).delete()
            db.query(Team).delete()
        db.commit()


def test_first_project_on_empty_install_is_explicit_and_can_create_task(api_ctx):
    client, login, factory, _ = api_ctx
    empty_workspace(factory)
    body = dict(name='客户支持', create_team=True, request_id='project-1')
    login('alice')
    assert client.post(FIRST, json=body).status_code == 403
    login('admin')
    for bad in ({'create_team': False}, {'name': '  '}, {'team_id': 'wrong'}, {'manager_ids': ['bob']}):
        assert client.post(FIRST, json={**body, **bad}).status_code in (400, 422)
    response = client.post(FIRST, json=body)
    assert response.status_code == 200, response.text
    project = response.json()
    assert project['manager_ids'] == ['admin']
    assert client.post(FIRST, json=body).json()['id'] == project['id']
    assert client.post(FIRST, json={**body, 'request_id': 'project-2'}).status_code == 409
    assert client.post(FIRST, json={**body, 'name': '改名'}).status_code == 409
    with factory() as db:
        team = db.query(Team).one()
        assert team.name == body['name'] and team.manager_id == 'admin'
        assert db.query(TeamMember).one().user_id == db.query(ProjectMember).one().user_id == 'admin'
        assert db.query(ProjectTeam).one().team_id == team.id
        assert db.query(Project).one().id == project['id']
    created = client.post(ADD, json=personal(project_id=project['id']))
    assert created.status_code == 200 and created.json()['status'] == 'todo'
    login('alice')
    assert not client.get('/api/v1/bootstrap').json()['projects']


def test_first_project_reuses_the_chosen_team_only(api_ctx):
    client, login, factory, _ = api_ctx
    empty_workspace(factory, keep_team=True)
    login('admin')
    body = dict(name='结算系统', request_id='first')
    assert client.post(FIRST, json={**body, 'create_team': True}).status_code == 409
    assert client.post(FIRST, json={**body, 'team_id': 'wrong'}).status_code in (403, 404, 422)
    created = client.post(FIRST, json={**body, 'team_id': 'team'})
    assert created.status_code == 200
    with factory() as db:
        assert db.query(Team).one().id == 'team'
        assert db.query(ProjectTeam).one().team_id == 'team'
        assert db.query(ProjectMember).one().user_id == 'admin'


def test_first_project_failure_leaves_no_empty_team(api_ctx, monkeypatch):
    from task_center import organization
    client, login, factory, _ = api_ctx
    empty_workspace(factory)
    login('admin')

    def reject(*args):
        raise AppError('FORBIDDEN', '无组织管理权限', 403)

    monkeypatch.setattr(organization, 'set_project_managers', reject)
    data = dict(name='结算系统', create_team=True, request_id='first')
    assert client.post(FIRST, json=data).status_code == 403
    with factory() as db:
        assert not db.scalar(select(Project)) and not db.scalar(select(Team)) and not db.scalar(select(Receipt))


def personal(**changes):
    return {'title': '核对十二月账单', 'project_id': 'project', 'request_id': 'first-item', **changes}


def test_first_task_title_only_then_submit_and_explicitly_review(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    body = personal(title='  核对十二月账单  ')
    response = client.post(ADD, json=body)
    assert response.status_code == 200, response.text
    task = response.json()
    assert task['status'] == 'todo' and task['title'] == body['title'].strip()
    assert task['owner_team_id'] == 'team' and task['owner_ids'] == ['alice']
    assert task['assignee_id'] == task['acceptor_id'] == task['created_by'] == 'alice'
    assert not any(task[key] for key in ('customer_id', 'due_date', 'actual_start_at', 'recorded_by_self',
                                          'ai_execution_confirmed', 'completed_at', 'accepted_at'))
    assert client.post(ADD, json=body).json()['id'] == task['id']
    assert client.post(ADD, json=personal(title='更改内容')).status_code == 409
    duplicate = client.post(ADD, json=personal(request_id='second-click'))
    assert duplicate.status_code == 409 and duplicate.json()['details']['task_id'] == task['id']
    item, = client.get(PLAN).json()['running']
    assert item['id'] == task['id'] and item['can_start'] and item['can_submit_own']
    with factory() as db:
        assert db.query(Task).count() == 1 and db.query(Receipt).count() == 1
        assert sorted(db.scalars(select(TaskEvent.action))) == ['create', 'publish']
    started = action(client, task, 'start')
    assert not client.get(PLAN).json()['running'][0].get('can_start')
    sent = action(client, started, 'submit-own', request_id='send', summary='已核对明细与合计')
    assert sent['status'] == 'pending_review' and not sent['accepted_at']
    plan = client.get(PLAN).json()
    assert not plan['done'] and [r['id'] for r in plan['review']] == [task['id']]
    with factory() as db:
        assert not db.scalar(select(TaskReview))
    accepted = action(client, sent, 'accept')
    assert accepted['status'] == 'accepted' and accepted['accepted_at']
    assert not accepted['recorded_by_self'] and not accepted['ai_execution_confirmed']
    assert client.get(PLAN).json()['done'][0]['id'] == task['id']
    # 已结束的周期任务允许再开。返回上次回执时取最新状态，不新建。
    assert client.post(ADD, json=body).json()['status'] == 'accepted'
    assert client.post(ADD, json=personal(request_id='next-month')).json()['id'] != task['id']


def test_first_task_rejects_injected_roles_and_unavailable_projects(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    for bad in ({'title': '  '}, {'assignee_id': 'bob'}, {'acceptor_id': 'bob'}, {'owner_ids': ['bob']},
                {'ai_execution_confirmed': True}, {'status': 'accepted'}, {'completed_on': str(today())},
                {'due_date': '2026-02-30'}, {'customer_id': 'other'}, {'project_id': 'secret'},
                {'owner_team_id': 'no-access'}, {'request_id': ''}):
        assert client.post(ADD, json=personal(**bad)).status_code in (400, 403, 422), bad
    with factory() as db:
        db.get(Project, 'project').status = 'paused'
        db.commit()
    assert client.post(ADD, json=personal()).status_code == 409
    with factory() as db:
        db.get(Project, 'project').status = 'active'
        db.get(User, 'alice').role = 'viewer'
        db.commit()
    login('alice')
    assert client.post(ADD, json=personal()).status_code == 403
    with factory() as db:
        assert not db.scalar(select(Task)) and not db.scalar(select(Receipt))


def test_choose_team_if_ambiguous_and_recheck_membership_on_replay(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    with factory() as db:
        db.add(Team(id='design', name='设计组', manager_id='admin'))
        db.flush()
        db.add(ProjectTeam(project_id='project', team_id='design'))
        db.commit()
    assert client.post(ADD, json=personal()).status_code == 422
    body = personal(owner_team_id='design', type='requirement', summary='核对每周明细',
                    due_date=str(today()+timedelta(days=1)))
    row = client.post(ADD, json=body).json()
    assert row['type'] == 'requirement' and row['description'] == body['summary']
    assert row['owner_team_id'] == 'design' and row['due_date'] == body['due_date']
    login('bob')
    assert client.get(TASKS+'/'+row['id']).status_code == 404
    login('alice')
    with factory() as db:
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
    assert client.post(ADD, json=body).status_code in (403, 404)


def test_duplicate_prompt_only_for_accessible_work_i_can_continue(api_ctx):
    client, login, _, _ = api_ctx
    login('admin')
    for who in ('bob', None):
        action(client, draft(client, title='可认领', assignee_id=who).json(), 'publish')
    private = action(client, draft(client, title=personal()['title'], assignee_id='bob').json(), 'publish')
    login('alice')
    conflict = client.post(ADD, json=personal(title='可认领'))
    assert conflict.status_code == 409 and conflict.json()['code'] == 'EXISTING_WORK'
    other = client.post(ADD, json=personal())
    assert other.status_code == 200 and other.json()['id'] != private['id']


def test_publish_failure_rolls_back_entire_first_task(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    login('alice')

    def fail_publish(self, ident, action_name, data):
        assert action_name == 'publish' and data['expected_version'] >= 1
        raise AppError('VERSION_CONFLICT', '任务已变更，请刷新后再操作', 409)

    with monkeypatch.context() as patch:
        patch.setattr(TaskService, 'action', fail_publish)
        assert client.post(ADD, json=personal()).status_code == 409
    with factory() as db:
        assert not db.scalar(select(Task)) and not db.scalar(select(TaskEvent)) and not db.scalar(select(Receipt))
    assert client.post(ADD, json=personal()).status_code == 200
