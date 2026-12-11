import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from task_center.core.database import Base
from task_center.core.security import principal_for_user, hash_password, verify_password
from task_center.core.errors import AppError
from task_center.models import User, Team, TeamMember, Project, ProjectMember, ProjectTeam, Task, WorkLog

@pytest.fixture
def ctx(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.sqlite3", connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def pragma(c, _):
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as db:
        admin = User(id="admin", name="主管", email="admin@test", password_hash="x", role="admin")
        a = User(id="alice", name="甲", email="a@test", password_hash="x")
        b = User(id="bob", name="乙", email="b@test", password_hash="x")
        db.add_all([admin,a,b]); db.flush()
        db.add(Team(id="team",name="研发",manager_id="admin")); db.add(Project(id="project",name="项目")); db.flush()
        db.add_all([ProjectTeam(project_id="project",team_id="team"),ProjectMember(project_id="project",user_id="admin",role="manager"),ProjectMember(project_id="project",user_id="alice"),ProjectMember(project_id="project",user_id="bob"),TeamMember(team_id="team",user_id="alice"),TeamMember(team_id="team",user_id="bob")]); db.commit()
        yield db, admin, a, b, factory

def draft(db, admin):
    from task_center.services import TaskService
    return TaskService(db, principal_for_user(admin)).create_task(dict(title="修复问题",project_id="project",owner_team_id="team",assignee_id="alice",acceptor_id="admin",acceptance_criteria="结果正确",due_date="2026-12-20"))

def test_password():
    h = hash_password("Secret123!")
    assert verify_password("Secret123!",h)
    assert not verify_password("wrong",h)

def test_lifecycle_and_rework_history(ctx):
    from task_center.services import TaskService
    db, admin, a, b, _ = ctx
    m=TaskService(db,principal_for_user(admin)); member=TaskService(db,principal_for_user(a))
    t=draft(db,admin); t=m.action(t['id'],'publish',{'expected_version':t['version']})
    assert TaskService(db,principal_for_user(b)).list_tasks()==[]
    with pytest.raises(AppError) as e: TaskService(db,principal_for_user(b)).get_task(t['id'])
    assert e.value.code=='NOT_FOUND'
    t=member.action(t['id'],'start',{'expected_version':t['version']})
    w=member.log_work(t['id'],{'work_date':'2026-12-11','minutes':60})
    t=member.action(t['id'],'submit',{'expected_version':t['version'],'summary':'完成','worklog_ids':[w['id']]})
    t=m.action(t['id'],'reject',{'expected_version':t['version'],'reason':'补充测试'})
    t=member.action(t['id'],'submit',{'expected_version':t['version'],'summary':'补充完成'})
    t=m.action(t['id'],'accept',{'expected_version':t['version']})
    assert t['status']=='accepted'
    assert len(m.list_deliveries(t['id']))==2

def test_conflict_and_required_file(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;m=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=m.update_task(t['id'],{'expected_version':1,'require_file':True})
    with pytest.raises(AppError) as e: m.update_task(t['id'],{'expected_version':1,'title':'stale'})
    assert e.value.code=='VERSION_CONFLICT'
    t=m.action(t['id'],'publish',{'expected_version':t['version']})
    s=TaskService(db,principal_for_user(a));t=s.action(t['id'],'start',{'expected_version':t['version']})
    with pytest.raises(AppError) as e:s.action(t['id'],'submit',{'expected_version':t['version'],'summary':'done'})
    assert e.value.code=='REQUIRED_FILE_MISSING'
    assert s.get_task(t['id'])['status']=='in_progress'

def test_reassign_keeps_original_work_and_draft_missing(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;m=TaskService(db,principal_for_user(admin)); t=m.create_task({'title':'待完善','project_id':'project','owner_team_id':'team'})
    assert 'assignee_id' in t['missing_fields']
    with pytest.raises(AppError) as e:m.action(t['id'],'publish',{'expected_version':1})
    assert e.value.code=='VALIDATION_ERROR'
    t=draft(db,admin);t=m.action(t['id'],'publish',{'expected_version':1})
    s=TaskService(db,principal_for_user(a));w=s.log_work(t['id'],{'work_date':'2026-12-10','minutes':90})
    t=m.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'调整'})
    assert db.get(WorkLog,w['id']).user_id=='alice'
    assert s.list_tasks()==[]

def test_invalid_state_and_scope(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;t=draft(db,admin);s=TaskService(db,principal_for_user(a))
    with pytest.raises(AppError) as e:s.action(t['id'],'publish',{'expected_version':1})
    assert e.value.code in ('NOT_FOUND','FORBIDDEN')
    m=TaskService(db,principal_for_user(admin))
    with pytest.raises(AppError) as e:m.action(t['id'],'accept',{'expected_version':1})
    assert e.value.code=='INVALID_TRANSITION'

def test_concurrent_daily_work_limit(ctx):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from sqlalchemy import func
    from task_center.services import TaskService
    db,admin,a,b,factory=ctx;t=draft(db,admin);t=TaskService(db,principal_for_user(admin)).action(t['id'],'publish',{'expected_version':1})
    barrier=Barrier(2)
    def enter(_):
        with factory() as session:
            barrier.wait()
            try:
                TaskService(session,principal_for_user(a)).log_work(t['id'],{'work_date':'2026-12-11','minutes':1000});return 'ok'
            except AppError as exc:session.rollback();return exc.code
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(enter,range(2)))
    assert sorted(results)==['VALIDATION_ERROR','ok']
    assert db.scalar(select(func.sum(WorkLog.minutes)))==1000

def test_admin_needs_explicit_sensitive_file_project_grant(ctx):
    from task_center.models import File
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;t=draft(db,admin)
    f=File(id='source',task_id=t['id'],kind='source',filename='s.txt',storage_key='x',created_by='alice',shared=False,sensitive=True,ready=True)
    db.add(f);db.commit()
    db.query(ProjectMember).filter_by(project_id='project',user_id='admin').delete();db.commit()
    assert not TaskService(db,principal_for_user(admin)).file_access(f)
    db.add(ProjectMember(project_id='project',user_id='admin',role='manager'));db.commit()
    assert TaskService(db,principal_for_user(admin)).file_access(f)

def test_one_source_can_link_two_tasks_without_auto_share(ctx):
    from task_center.models import File
    from task_center.services import TaskService
    db,admin,a,b,_=ctx
    f=File(id='source',kind='source',filename='s.txt',storage_key='x',created_by='admin',shared=False,ready=True)
    db.add(f);db.commit();svc=TaskService(db,principal_for_user(admin))
    args=dict(title='有来源的任务',project_id='project',owner_team_id='team',source_file_ids=['source'])
    one=svc.create_task(args);two=svc.create_task(args)
    assert one['source_file_ids']==two['source_file_ids']==['source']
    assert not TaskService(db,principal_for_user(a)).file_access(f)

def test_attachment_binding_cannot_exceed_quota(ctx):
    from task_center.models import File
    from task_center.services import TaskService
    db,admin,a,b,_=ctx
    ids=[]
    for i in range(21):
        ident=f'f{i}';ids.append(ident);db.add(File(id=ident,kind='template',filename='t.txt',storage_key=ident,created_by='admin',ready=True))
    db.commit()
    with pytest.raises(AppError) as e:TaskService(db,principal_for_user(admin)).create_task(dict(title='overflow',project_id='project',owner_team_id='team',template_file_ids=ids))
    assert e.value.code=='QUOTA_EXCEEDED'
