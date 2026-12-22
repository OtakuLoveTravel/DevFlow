"""全组织只读成员只能维护自己创建的任务，其他管理关系不能覆盖系统限制。"""
import pytest
from sqlalchemy import select

from test_api import api_ctx, make_task
from task_center.core.errors import AppError
from task_center.core.security import hash_password, principal_for_user
from task_center.deployment_models import Deployment
from task_center.integrations.records import ReportSnapshot
from task_center.models import (Customer, ProjectMember, ProjectTeam, Task, TaskEvent,
                                Team, TeamMember, User, WorkLog)
from task_center.services import TaskService


@pytest.fixture
def viewer(api_ctx):
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.add(User(id='reader', name='查阅人', email='reader@example.local',
                    role='viewer', password_hash=hash_password('Test123!')))
        db.add(Customer(id='other', name='未关联客户'))
        db.add(Team(id='other', name='另一个团队', manager_id='admin'))
        db.flush()
        db.add(ProjectTeam(project_id='secret', team_id='other'))
        db.add(ProjectMember(project_id='secret', user_id='admin', role='manager'))
        db.add(Task(id='other', project_id='secret', owner_team_id='other', title='其他项目',
                    number='OTHER', created_by='admin', assignee_id='admin', status='in_progress'))
        db.flush()
        db.add(WorkLog(task_id='other', work_date='2026-12-08', user_id='admin', minutes=24, note='联调'))
        db.commit()
    login('reader')
    return client, login, factory


def test_only_admin_can_assign_organization_reader(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    created = c.post('/api/v1/users', json={'role': 'viewer', 'name': '旁听'})
    assert created.status_code == 200 and created.json()['role'] == 'viewer'
    assert c.patch('/api/v1/users/alice', json={'role': 'viewer'}).status_code == 200
    login('bob')
    assert c.patch('/api/v1/users/bob', json={'role': 'viewer'}).status_code == 403
    assert {p['id'] for p in c.get('/api/v1/projects').json()} == {'project'}
    with factory() as db:
        assert db.get(User, 'bob').role == 'member'


def test_reader_sees_unassigned_projects_people_and_work_without_management(viewer):
    c, login, _ = viewer
    boot = c.get('/api/v1/bootstrap').json()
    assert {p['id'] for p in boot['projects']} == {'project', 'secret'}
    assert {t['id'] for t in boot['teams']} == {'team', 'other'}
    assert {u['id'] for u in boot['users']} == {'admin', 'alice', 'bob', 'reader'}
    assert not any('password_hash' in u for u in boot['users'])
    assert boot['user']['managed_team_ids'] == boot['user']['managed_project_ids'] == []
    assert [item['id'] for item in boot['customers']] == ['other']
    assert c.get('/api/v1/customers').json() == boot['customers']
    assert [t['id'] for t in c.get('/api/v1/tasks').json()] == ['other']
    assert c.get('/api/v1/tasks/other').json()['allowed_actions'] == []
    assert c.get('/api/v1/tasks/other/worklogs').status_code in (404, 405)
    assert c.get('/api/v1/dashboard/organization-signals').status_code == 200
    query = '?team_id=other&start=2026-12-07&end=2026-12-14'
    assert c.get('/api/v1/dashboard/team-workload'+query).status_code==404
    summary = c.get('/api/v1/reports/summary' + query).json()
    assert {t['id'] for t in summary['tasks']} == {'other'}
    assert 'actual_minutes' not in summary['totals']
    login('alice')
    assert c.get('/api/v1/tasks/other').status_code == 404


@pytest.mark.parametrize('scope', ['team', 'personal'])
def test_reports_preview_across_teams_without_creating_snapshots(viewer, scope):
    c, login, factory = viewer
    params = dict(team_id='team', report_type=scope, date='2026-12-08')
    if scope == 'personal':
        params['user_id'] = 'alice'
    for cadence in ('daily', 'weekly', 'monthly'):
        path = '/api/v1/reports/' + ('daily' if cadence == 'daily' else 'stage')
        query = params if cadence == 'daily' else dict(params, cadence=cadence)
        result = c.get(path, params=query)
        assert result.status_code == 200, result.text
        assert not result.json().get('can_generate')
        assert c.get(path + '/history', params=query).json() == []
        for action in ('/generate', '/autosave'):
            assert c.post(path + action, json=query).status_code == 403
    with factory() as db:
        assert db.scalar(select(ReportSnapshot)) is None
    login('admin')
    saved = c.post('/api/v1/reports/stage/generate', json=dict(params, cadence='weekly'))
    assert saved.status_code == 200, saved.text
    login('reader')
    history = c.get('/api/v1/reports/stage/history', params=params).json()
    assert history[0]['snapshot_id'] == saved.json()['snapshot_id']


def test_reader_can_edit_delete_and_restore_own_tasks_even_without_project_role(viewer):
    c, _, factory = viewer
    new = c.post('/api/v1/tasks', json=dict(title='自建工单', type='ticket', project_id='secret',
                 owner_team_id='other', created_by='admin', assignee_id='admin', acceptor_id='admin'))
    assert new.status_code == 200, new.text
    draft = new.json()
    assert draft['created_by'] == 'reader'
    assert {'edit', 'discard_draft', 'publish'} <= set(draft['allowed_actions'])
    path = '/api/v1/tasks/' + draft['id']
    assert c.post('/api/v1/files', files={'file': ('proof.txt', b'proof')},
                  data={'task_id': draft['id'], 'kind': 'source'}).status_code == 200
    edit = c.patch(path, json={'title': '已补材料', 'expected_version': draft['version']}).json()
    assert edit['title'] == '已补材料'
    assert c.post(path + '/discard_draft', json={'expected_version': draft['version']}).status_code == 409
    deleted = c.post(path + '/discard_draft', json={'expected_version': edit['version']}).json()
    assert deleted['allowed_actions'] == ['restore_draft']
    assert [t['id'] for t in c.get('/api/v1/tasks/recycled-drafts').json()] == [draft['id']]
    restored = c.post(path + '/restore_draft', json={'expected_version': deleted['version']}).json()
    published = c.post(path + '/publish', json={'expected_version': restored['version']}).json()
    assert published['status'] == 'todo'
    updated = c.patch(path, json={'title': '发布后更正', 'expected_version': published['version']}).json()
    assert updated['title'] == '发布后更正' and 'discard_task' in updated['allowed_actions']
    assert c.post(path + '/start', json={'expected_version': updated['version']}).status_code == 403
    deleted = c.post(path + '/discard_task', json={'expected_version': updated['version']}).json()
    assert deleted['allowed_actions'] == ['restore_task']
    assert draft['id'] not in {row['id'] for row in c.get('/api/v1/tasks').json()}
    assert c.get('/api/v1/tasks/recycled-drafts').json() == []
    assert c.get('/api/v1/tasks/recycled-drafts?include_published=true').json()[0]['id'] == draft['id']
    restored = c.post(path + '/restore_task', json={'expected_version': deleted['version']}).json()
    assert restored['status'] == 'todo' and restored['title'] == '发布后更正'
    with factory() as db:
        assert {'discard_task', 'restore_task'} <= set(db.scalars(select(TaskEvent.action).filter_by(task_id=draft['id'])))
        assert db.scalar(select(ProjectMember).filter_by(user_id='reader')) is None


def test_reader_cannot_use_inherited_manager_executor_or_acceptor_authority(viewer):
    c, login, factory = viewer
    login('admin')
    draft = make_task(c)
    with factory() as db:
        db.add(ProjectMember(project_id='project', user_id='reader', role='manager'))
        db.add(TeamMember(team_id='team', user_id='reader', role='manager'))
        row = db.get(Task, draft['id'])
        row.assignee_id = row.acceptor_id = 'reader'
        db.commit()
    login('reader')
    me = c.get('/api/v1/bootstrap').json()['user']
    assert me['managed_project_ids'] == me['managed_team_ids'] == []
    path = '/api/v1/tasks/' + draft['id']
    assert c.get(path).json()['allowed_actions'] == []
    for method, route, body in [
        ('patch', '/users/reader', {'role': 'manager'}),
        ('patch', '/users/bob', {'skills': ['更新']}),
        ('patch', '/teams/team', {'name': '修改'}),
        ('patch', '/projects/project', {'status': 'paused'}),
        ('post', '/customers', {'name': '新增'}),
        ('post', '/availability', {'user_id': 'reader', 'start_date': '2026-12-11', 'end_date': '2026-12-11'}),
        ('post', '/agent-credentials', {'project_ids': ['project']}),
        ('post', '/tasks/batch-drafts', {'action': 'discard', 'tasks': [{'id': draft['id'], 'expected_version': 1}]}),
        ('post', '/tasks/batch-publish', {'tasks': [{'id': draft['id'], 'expected_version': 1}]}),
        ('post', '/conversations', {'project_id': 'project', 'owner_team_id': 'team'}),
    ]:
        response = c.request(method, '/api/v1' + route, json=body)
        assert response.status_code in (403, 404), (route, response.text)
    assert c.patch(path, json={'expected_version': 1, 'title': '修改'}).status_code in (403, 404)
    assert c.post('/api/v1/files', files={'file': ('draft.txt', b'sample')},
                  data={'task_id': draft['id'], 'kind': 'source'}).status_code in (403, 404)
    with factory() as db:
        reader = TaskService(db, principal_for_user(db.get(User, 'reader')))
        row = db.get(Task, draft['id'])
        assert row.version == 1 and row.status == 'draft'
        for status, actions in [('draft', ('publish', 'discard_draft')),
                                ('todo', ('claim', 'start', 'set_ai_execution', 'discard_task')),
                                ('pending_review', ('accept', 'reject', 'cancel', 'set_owners'))]:
            row.status = status
            db.commit()
            assert reader.task_dict(row)['allowed_actions'] == []
            for action in actions:
                with pytest.raises(AppError) as error:
                    reader.action(row.id, action, {'expected_version': row.version})
                assert error.value.code == 'FORBIDDEN'
            assert row.version == 1


def test_reader_deployment_summary_never_decrypts_credentials_or_source(viewer):
    c, _, factory = viewer
    with factory() as db:
        db.add(Deployment(id='deployment', project_id='secret', name='业务系统', created_by='admin',
                          updated_by='admin', server_secret='not-ciphertext', server_username='protected',
                          database_address='private', notes='private', source_secret='protected'))
        db.commit()
    listing = c.get('/api/v1/deployments').json()
    assert len(listing) == 1 and listing[0]['name'] == '业务系统' and not listing[0]['can_edit']
    detail = c.get('/api/v1/deployments/deployment').json()
    assert detail == listing[0]
    assert 'protected' not in str(detail) and 'private' not in str(detail)
    assert 'server_password' not in detail and 'database_password' not in detail
    assert c.post('/api/v1/deployments/deployment/reveal', json={'kind': 'server'}).status_code == 403
    assert c.patch('/api/v1/deployments/deployment', json={'name': '修改', 'expected_version': 1}).status_code == 403


def test_reader_can_open_saved_team_week_without_sensitive_files(viewer):
    c, login, _ = viewer
    login('admin')
    task = c.post('/api/v1/tasks', json={
        'title':'隔离资料的周报', 'project_id':'project', 'owner_team_id':'team', 'assignee_id':'admin',
        'start_date':'2026-12-07','due_date':'2026-12-09',
    }).json()
    path = '/api/v1/tasks/' + task['id']
    def attach(name, sensitive):
        response = c.post('/api/v1/files', files={'file':(name, name.encode())},
                          data={'task_id':task['id'], 'kind':'template', 'sensitive':sensitive})
        assert response.status_code == 200, response.text
        return response.json()
    hidden = attach('restricted.txt', True)
    shared = attach('public.txt', False)
    version = c.get(path).json()['version']
    assert c.post(path+'/publish', json={'expected_version':version}).status_code==200
    week = {'team_id':'team', 'week_start':'2026-12-07'}
    report = c.post('/api/v1/reports/weekly/generate', json=dict(week, recipients=[]))
    assert report.status_code==200 and hidden['id'] in report.text and shared['id'] in report.text
    login('reader')
    assert c.get(path).json()['template_file_ids']==[shared['id']]
    history = c.get('/api/v1/reports/weekly/history', params={'team_id':'team'})
    assert report.json()['snapshot_id'] in history.text
    seen = c.get('/api/v1/reports/weekly', params=dict(week, snapshot_id=report.json()['snapshot_id']))
    assert seen.status_code==200, seen.text
    assert shared['id'] in seen.text and shared['filename'] in seen.text
    for key in ('filename','id','sha256'):
        assert hidden[key] not in seen.text
    login('admin')
    assert hidden['id'] in c.get('/api/v1/reports/weekly',params=week).text
