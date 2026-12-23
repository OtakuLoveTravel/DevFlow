"""执行目录和客户分支变更只撤销实际执行上下文已改变的租约。"""
import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import dispatch
from task_center.models import ProjectCustomer, ProjectMember, Task, UserWorkspace
from task_center.workspace import WorkspaceService, busy_code_tasks, link_customer, patch_branch
from test_api import api_ctx
from test_customer_workspaces import customer_ctx
from test_task_dispatch import subscription


@pytest.fixture
def leased(customer_ctx):
    db, admin, alice, bob = customer_ctx
    db.add_all([
        ProjectMember(project_id='other', user_id='alice'),
        ProjectCustomer(project_id='project', customer_id='c2', git_branch='customer/two'),
        UserWorkspace(id='default', user_id='alice', project_id='project', local_directory='/repo'),
        UserWorkspace(id='override', user_id='alice', project_id='project', customer_id='c2',
                      customer_key='c2', local_directory='/custom'),
    ])
    for user in (alice, bob):
        db.add(AgentCredential(id=user.id, name=user.name, token_hash=user.id, user_id=user.id,
                               project_ids=['project','other'], created_by=admin.id))
    for ident, project, customer, executor in [
        ('base','project',None,'alice'), ('inherited','project','c1','alice'),
        ('custom','project','c2','alice'), ('other-user','project','c1','bob'),
        ('other-project','other','c1','alice'), ('inactive','project','c1','alice'),
    ]:
        db.add(Task(id=ident, title=ident, number=ident, project_id=project, customer_id=customer,
                    status='in_progress', assignee_id=executor, owner_team_id='team', created_by='admin'))
        db.flush()
        db.add(TaskLease(id=ident, task_id=ident, assignee_id=executor, credential_id=executor,
                         active=ident!='inactive', expires_at='2099-12-14T12:00:00+00:00'))
    db.commit()
    return db, WorkspaceService(db, principal_for_user(alice)), principal_for_user(admin)


def inactive(db):
    db.expire_all()
    return set(db.scalars(select(TaskLease.task_id).where(TaskLease.active.is_(False))))


def directory(path, customer=None):
    return dict(project_id='project', customer_id=customer, local_directory=path)


@pytest.mark.parametrize('root,child,other', [
    ('/repo/./', '/repo/ui', '/repo-extra'),
    ('~/app', '~/app/src', '~/apps'),
    ('C:/Work/App', r'c:\work\app\src', 'C:/Work/Apps'),
])
def test_only_authorized_overlapping_code_directories_are_busy(leased,root,child,other):
    db, _, _ = leased
    db.get(UserWorkspace,'default').local_directory = root
    db.get(UserWorkspace,'override').local_directory = other
    db.add(UserWorkspace(user_id='alice', project_id='other', local_directory=child))
    db.add(UserWorkspace(user_id='bob', project_id='project', local_directory=root))
    for task in db.scalars(select(Task)):
        task.type = 'development'
    running = db.get(Task,'base')
    running.ai_confirmations = {'alice':{'at':'2026-12-01','instructions':'验证目录冲突'}}
    db.commit()
    ids = ['base','inherited','custom','other-project']
    assert busy_code_tasks(db, 'alice', ids) == {'inherited','other-project'}
    assert not busy_code_tasks(db, 'bob', ['other-user'])
    db.get(TaskLease,'base').expires_at='2000-01-01T00:00:00+00:00'
    db.commit()
    assert not busy_code_tasks(db, 'alice', ids)


@pytest.mark.parametrize('action', ['change','delete'])
def test_default_workspace_change_only_affects_the_owners_inherited_tasks(leased, action):
    db, svc, _ = leased
    if action == 'delete':
        svc.delete('default')
    else:
        svc.save(directory('/new'))
    assert inactive(db) == {'inactive','base','inherited'}
    assert svc.context('project','c2')['local_directory'] == '/custom'


@pytest.mark.parametrize('action', ['add','change','delete'])
def test_override_change_or_fallback_only_invalidates_its_customer(leased, action):
    db, svc, _ = leased
    if action == 'delete':
        svc.delete('override')
        assert svc.context('project','c2')['local_directory'] == '/repo'
    else:
        svc.save(directory('/new','c1' if action=='add' else 'c2'))
    assert inactive(db) == {'inactive','inherited' if action=='add' else 'custom'}


def test_same_effective_path_and_override_fallback_keep_lease(leased):
    db, svc, _ = leased
    svc.save(directory('  /repo/  '))
    saved = svc.save(directory('/repo','c1'))
    svc.delete(saved['id'])
    assert inactive(db) == {'inactive'}


@pytest.mark.parametrize('reverse', [False, True])
def test_atomic_batch_compares_only_the_final_effective_directory(leased, reverse):
    db, svc, _ = leased
    items = [directory('/new'), directory('/repo','c1'), directory('/new-c2','c2')]
    svc.save_batch({'items':items[::-1] if reverse else items})
    assert inactive(db) == {'inactive','base','custom'}


@pytest.mark.parametrize('operation', ['link-new','link-existing','patch','clear'])
def test_customer_branch_change_revokes_all_assignees_in_exact_project_and_customer(leased, operation):
    db, _, admin = leased
    if operation == 'link-new':
        db.query(ProjectCustomer).filter_by(customer_id='c1').delete()
        db.commit()
    if operation.startswith('link'):
        link_customer('project', {'customer_id':'c1','git_branch':'new-branch'}, admin, db)
    else:
        patch_branch('project','c1', {'git_branch':'' if operation=='clear' else 'new-branch'}, admin, db)
    assert inactive(db) == {'inactive','inherited','other-user'}


def test_noop_branch_edit_and_denied_mutations_keep_all_active_leases(leased):
    db, svc, admin = leased
    link_customer('project', {'customer_id':'c1'}, admin, db)
    patch_branch('project','c1', {'git_branch':'customer/one'}, admin, db)
    with pytest.raises(AppError):
        patch_branch('project','c1', {'git_branch':'new'}, svc.actor, db)
    db.rollback()
    with pytest.raises(AppError):
        svc.save_batch({'items':[directory('/new'),directory('invalid','c1')]})
    db.rollback()
    assert inactive(db) == {'inactive'}
    assert svc.context('project','c1')['local_directory'] == '/repo'


def test_real_claim_cannot_write_after_workspace_changed_then_restored(subscription):
    client, factory, task, key = subscription
    claim = dispatch(key['token'], 'claim_task', dict(task_id=task['id'], expected_version=task['version'],
                                                      request_id='workspace-claim'))['data']
    for path in ['/new','/secret/alice']:
        assert client.put('/api/v1/workspaces', json=directory(path)).status_code == 200
    with pytest.raises(AppError) as denied:
        dispatch(key['token'], 'update_progress', dict(task_id=task['id'], lease_id=claim['lease_id'],
                 expected_version=claim['version'], request_id='workspace-late', progress=60, note='旧执行'))
    assert denied.value.code == 'LEASE_EXPIRED'
    with factory() as db:
        assert db.get(Task, task['id']).progress != 60


def test_directory_changes_follow_the_actual_lease_holder_even_for_collaborators(leased):
    from task_center.models import TaskCollaborator
    db, svc, _ = leased
    db.get(Task, 'inherited').assignee_id = 'bob'
    db.get(Task, 'other-user').assignee_id = 'alice'
    db.add_all([TaskCollaborator(task_id='inherited', user_id='alice'),
                TaskCollaborator(task_id='other-user', user_id='bob')])
    db.commit()
    svc.save(directory('/new','c1'))
    assert inactive(db) == {'inactive','inherited'}


def test_directory_and_lease_revocations_are_rolled_back_together(leased):
    db, svc, _ = leased
    svc.save(directory('/new'), commit=False)
    assert inactive(db) == {'inactive','base','inherited'}
    db.rollback()
    assert inactive(db) == {'inactive'}
    assert svc.context('project','c1')['local_directory'] == '/repo'
