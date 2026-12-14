import pytest
from sqlalchemy import create_engine,select
from sqlalchemy.orm import sessionmaker
from task_center.core.database import Base
from task_center.models import User,Team,Project,ProjectMember,ProjectTeam,Customer,ProjectCustomer,Task
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError

@pytest.fixture
def customer_ctx(tmp_path):
    engine=create_engine(f'sqlite:///{tmp_path}/workspace.sqlite3');Base.metadata.create_all(engine)
    with sessionmaker(engine,expire_on_commit=False)() as db:
        admin=User(id='admin',name='管理员',username='admin',email=None,password_hash='x',role='admin')
        a=User(id='alice',name='甲',username='甲',email=None,password_hash='x',role='member')
        b=User(id='bob',name='乙',username='乙',email=None,password_hash='x',role='member')
        db.add_all([admin,a,b]);db.flush();db.add(Team(id='team',name='团队',manager_id='admin'));db.add_all([Project(id='project',name='产品',git_url='git@example.com:org/repo.git'),Project(id='other',name='别的项目')]);db.flush()
        for user in ['admin','alice','bob']:db.add(ProjectMember(project_id='project',user_id=user,role='manager' if user=='admin' else 'member'))
        db.add(ProjectTeam(project_id='project',team_id='team'));db.add_all([Customer(id='c1',name='客户一'),Customer(id='c2',name='客户二')]);db.flush();db.add(ProjectCustomer(project_id='project',customer_id='c1',git_branch='customer/one'));db.commit()
        yield db,admin,a,b
    engine.dispose()

def test_workspace_is_private_and_customer_can_override_project(customer_ctx):
    from task_center.workspace import WorkspaceService
    db,admin,a,b=customer_ctx;service=WorkspaceService(db,principal_for_user(a))
    service.save({'project_id':'project','local_directory':'/Users/alice/repo'})
    service.save({'project_id':'project','customer_id':'c1','local_directory':'/Users/alice/customer-one'})
    assert service.context('project','c1')['local_directory']=='/Users/alice/customer-one'
    assert service.context('project',None)['local_directory']=='/Users/alice/repo'
    assert WorkspaceService(db,principal_for_user(b)).list()==[]
    assert WorkspaceService(db,principal_for_user(admin)).list()==[]

def test_cross_project_customer_and_paths_rejected(customer_ctx):
    from task_center.workspace import WorkspaceService
    db,admin,a,b=customer_ctx;s=WorkspaceService(db,principal_for_user(a))
    for body in [{'project_id':'other','local_directory':'/tmp/a'},{'project_id':'project','customer_id':'c2','local_directory':'/tmp/a'},{'project_id':'project','local_directory':'relative/path'}]:
        with pytest.raises(AppError):s.save(body)

def test_task_customer_filter_and_execution_context(customer_ctx):
    from task_center.workspace import WorkspaceService
    from task_center.services import TaskService
    db,admin,a,b=customer_ctx;WorkspaceService(db,principal_for_user(a)).save({'project_id':'project','customer_id':'c1','local_directory':'~/work/project'})
    svc=TaskService(db,principal_for_user(admin));t=svc.create_task({'title':'客户任务','project_id':'project','owner_team_id':'team','customer_id':'c1','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'通过','deliverable':'成果'})
    t=svc.action(t['id'],'publish',{'expected_version':t['version']})
    data=TaskService(db,principal_for_user(a)).get_task(t['id'])
    assert data['customer_name']=='客户一'
    assert data['execution_context']['git_branch']=='customer/one'
    assert data['execution_context']['local_directory']=='~/work/project'
    assert svc.list_tasks({'customer_id':'c2'})==[]

def test_git_input_never_accepts_embedded_password_or_bad_branch():
    from task_center.workspace import validate_git_url,validate_branch
    assert validate_git_url('git@example.com:org/repo.git')=='git@example.com:org/repo.git'
    for value in ['https://name:secret@example.com/repo','javascript:alert(1)','/tmp/local-repo']:
        with pytest.raises(AppError):validate_git_url(value)
    for value in ['../main','bad branch','refs/heads/test.lock','x@{1}']:
        with pytest.raises(AppError):validate_branch(value)

def test_pause_resume_permissions_versions_and_source_immutability(customer_ctx):
    from task_center.services import TaskService
    db,admin,a,b=customer_ctx;s=TaskService(db,principal_for_user(admin))
    t=s.create_task({'title':'暂停任务','project_id':'project','owner_team_id':'team','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'通过','deliverable':'成果'})
    obj=db.get(Task,t['id']);obj.fields={'source':{'raw':{'values':{'原文':'保留'}}}};db.commit()
    with pytest.raises(AppError) as err:s.update_task(t['id'],{'expected_version':t['version'],'fields':{}})
    assert err.value.code=='FIELD_LOCKED'
    t=s.action(t['id'],'publish',{'expected_version':t['version']})
    with pytest.raises(AppError) as err:TaskService(db,principal_for_user(a)).action(t['id'],'pause',{'expected_version':t['version']})
    assert err.value.code=='FORBIDDEN'
    t=s.action(t['id'],'pause',{'expected_version':t['version'],'reason':'暂缓'})
    assert t['status']=='paused' and 'resume' in t['allowed_actions']
    with pytest.raises(AppError) as err:s.action(t['id'],'start',{'expected_version':t['version']})
    assert err.value.code=='INVALID_TRANSITION'
    with pytest.raises(AppError) as err:s.action(t['id'],'resume',{'expected_version':t['version']-1})
    assert err.value.code=='VERSION_CONFLICT'
    db.rollback()
    t=s.action(t['id'],'resume',{'expected_version':t['version']})
    assert t['status']=='todo' and t['fields']['source']['raw']['values']['原文']=='保留'

def test_imported_pending_review_without_delivery_can_return_for_real_submission(customer_ctx):
    from task_center.services import TaskService
    db,admin,a,b=customer_ctx;s=TaskService(db,principal_for_user(admin))
    t=s.create_task({'title':'历史待测试','project_id':'project','owner_team_id':'team','assignee_id':'alice','acceptor_id':'admin'})
    obj=db.get(Task,t['id']);obj.status='pending_review';obj.source_status='开发完成（等待测试）';db.commit()
    returned=s.action(t['id'],'reject',{'expected_version':t['version'],'reason':'需补交可核查成果'})
    assert returned['status']=='in_progress'


def test_customer_only_workspace_counts_once_without_leaking_into_defaults(customer_ctx):
    from task_center.workspace import WorkspaceService
    db, _, alice, bob = customer_ctx
    service = WorkspaceService(db, principal_for_user(alice))
    service.save({'project_id':'project','customer_id':'c1','local_directory':'/client'})
    status = service.status()
    assert status['missing_count'] == 0
    item, = status['projects']
    assert item['workspace_configured'] and item['customer_directory_count'] == 1
    assert not item['local_directory'] and not item['default_configured']
    assert not service.context('project')['workspace_configured']
    assert not service.context('project','c2')['workspace_configured']
    assert service.context('project','c1')['local_directory'] == '/client'
    assert WorkspaceService(db,principal_for_user(bob)).status()['missing_count'] == 1
    service.delete(service.list()[0]['id'])
    assert service.status()['missing_count'] == 1
