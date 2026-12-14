import pytest
from sqlalchemy import create_engine, event,select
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
    return TaskService(db, principal_for_user(admin)).create_task(dict(title="修复问题",project_id="project",owner_team_id="team",assignee_id="alice",acceptor_id="admin",acceptance_criteria="结果正确",deliverable="修复代码与测试证据",due_date="2026-12-20"))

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
    published=m.action(t['id'],'publish',{'expected_version':1})
    assert published['status']=='todo' and published['acceptor_id']=='admin'
    t=draft(db,admin);t=m.action(t['id'],'publish',{'expected_version':1})
    s=TaskService(db,principal_for_user(a));w=s.log_work(t['id'],{'work_date':'2026-12-10','minutes':90})
    t=m.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'调整'})
    assert db.get(WorkLog,w['id']).user_id=='alice'
    assert t['id'] in {row['id'] for row in s.list_tasks()}
    assert t['id'] not in {row['id'] for row in s.list_tasks({'mine':True})}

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

def test_common_list_batches_related_data(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx
    for i in range(100):db.add(Task(id=f'perf{i}',number=f'TC-P{i}',title='查询容量',project_id='project',owner_team_id='team',assignee_id='alice',status='todo',created_by='admin'))
    db.commit();statements=[]
    def count_sql(*args):statements.append(args[2])
    event.listen(db.get_bind(),'before_cursor_execute',count_sql)
    try:rows=TaskService(db,principal_for_user(admin)).list_tasks()
    finally:event.remove(db.get_bind(),'before_cursor_execute',count_sql)
    assert len(rows)==100
    assert len(statements)<30,len(statements)

def test_simple_task_publishes_without_delivery_requirements(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin))
    t=svc.create_task(dict(title='新加txt文件',project_id='project',owner_team_id='team',owner_ids=['alice']))
    result=svc.action(t['id'],'publish',{'expected_version':t['version']})
    assert result['status']=='todo' and result['acceptor_id']=='alice'
    assert not result['deliverable'] and not result['acceptance_criteria'] and not result['due_date']

def test_reschedule_retains_all_plan_dates(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.update_task(t['id'],{'expected_version':1,'test_date':'2026-12-15','review_date':'2026-12-16','release_date':'2026-12-17'})
    t=svc.action(t['id'],'publish',{'expected_version':t['version']})
    t=svc.action(t['id'],'reschedule',{'expected_version':t['version'],'release_date':'2026-12-19','reason':'窗口调整'})
    assert t['plan_versions'][0]['release_date']=='2026-12-17'
    assert t['plan_versions'][1]['release_date']=='2026-12-19'

def test_recommendation_override_is_audited(ctx):
    from task_center.models import TaskEvent
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));candidates=svc.recommend({'project_id':'project','skills':[]})
    rid=candidates[0]['recommendation_id']
    t=svc.create_task(dict(title='有推荐的草稿',project_id='project',owner_team_id='team',assignee_id='alice',recommendation_id=rid))
    ev=db.scalar(select(TaskEvent).where(TaskEvent.task_id==t['id'],TaskEvent.action=='recommendation_selection'))
    assert ev.details['recommendation_id']==rid and ev.details['selected_user_id']=='alice'

def test_actual_test_and_start_are_separate_from_plan(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.action(t['id'],'publish',{'expected_version':1});t=svc.action(t['id'],'start',{'expected_version':t['version']})
    assert t['actual_start_at'] and not t['actual_test_at']
    t=svc.action(t['id'],'record_test',{'expected_version':t['version'],'actual_test_at':'2026-12-11T16:30:00+08:00','note':'集成测试通过'})
    assert t['actual_test_at']=='2026-12-11T16:30:00+08:00' and t['status']=='in_progress'

def test_collaborators_cannot_read_other_persons_work_details(ctx):
    from task_center.services import TaskService
    from task_center.models import TaskCollaborator
    db,admin,a,b,_=ctx;m=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    db.add(TaskCollaborator(task_id=t['id'],user_id='bob'));db.commit();t=m.action(t['id'],'publish',{'expected_version':1})
    sa=TaskService(db,principal_for_user(a));sb=TaskService(db,principal_for_user(b))
    sa.log_work(t['id'],{'minutes':10,'work_date':'2026-12-11'});sb.log_work(t['id'],{'minutes':20,'work_date':'2026-12-11','note':'不向其他成员展示的工时说明'})
    assert {r['user_id'] for r in sa.list_worklogs(t['id'])}=={'alice'}
    assert not [e for e in sa.list_events(t['id']) if e['action']=='worklog' and e['actor_id']=='bob']
    assert len(m.list_worklogs(t['id']))==2

def test_whitespace_optional_delivery_requirements_do_not_block_publish(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.update_task(t['id'],{'expected_version':1,'deliverable':' \n ','acceptance_criteria':'  '})
    assert svc.action(t['id'],'publish',{'expected_version':t['version']})['status']=='todo'

def test_standalone_draft_human_edit_is_protected(ctx):
    from task_center.services import TaskService
    from task_center.core.security import Principal
    from task_center.integrations.records import DraftMeta,DraftRevision
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));t=draft(db,admin)
    t=svc.update_task(t['id'],{'expected_version':1,'title':'人工确认'})
    meta=db.scalar(select(DraftMeta).where(DraftMeta.task_id==t['id']))
    assert meta and meta.conversation_id is None and 'title' in meta.locked_fields
    t=svc.action(t['id'],'set_ai_execution',{'expected_version':t['version'],'ai_execution_confirmed':True,'ai_instructions':'按人工确认标题处理指定任务并提供完整测试证据。'})
    actor=Principal('admin','admin','主管',agent_id='test',scopes=['tasks:create','tasks:write'],project_ids=['project'])
    with pytest.raises(AppError) as e:TaskService(db,actor).update_task(t['id'],{'expected_version':t['version'],'title':'不应覆盖'})
    assert e.value.code=='FIELD_LOCKED'

def test_second_manager_can_confirm_existing_recommendation(ctx):
    from task_center.services import TaskService
    db,admin,a,b,_=ctx;svc=TaskService(db,principal_for_user(admin));rec=svc.recommend({'project_id':'project'})
    t=svc.create_task(dict(title='接手确认',project_id='project',owner_team_id='team',assignee_id='alice',recommendation_id=rec[0]['recommendation_id']))
    b.role='manager';db.scalar(select(ProjectMember).where(ProjectMember.project_id=='project',ProjectMember.user_id=='bob')).role='manager';db.commit()
    updated=TaskService(db,principal_for_user(b)).update_task(t['id'],{'expected_version':1,'assignee_id':'bob'})
    assert updated['assignee_id']=='bob'
