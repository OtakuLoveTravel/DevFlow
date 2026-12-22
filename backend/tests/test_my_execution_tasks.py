from test_extended import ext_ctx,ext_draft
from test_api import api_ctx
from test_mcp import mcp_db,published_task
from task_center.models import Task,TaskCollaborator,TaskOwner,Project,ProjectMember,WorkLog
from task_center.services import TaskService
from task_center.core.security import principal_for_user
from task_center.integrations.reporting import summary


def add(db,admin,**fields):
    task=db.get(Task,ext_draft(db,admin)['id']);task.status='todo'
    for key,value in fields.items():setattr(task,key,value)
    db.commit();return task


def test_mine_only_executor_or_collaborator_not_owner_creator_manager(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx
    owner_only=add(db,admin,assignee_id=bob.id,created_by=alice.id)
    db.add(TaskOwner(task_id=owner_only.id,user_id=alice.id))
    own=add(db,admin,assignee_id=alice.id)
    collaborative=add(db,admin,assignee_id=bob.id)
    db.add(TaskCollaborator(task_id=collaborative.id,user_id=alice.id));db.commit()
    ids={t['id'] for t in TaskService(db,principal_for_user(alice)).list_tasks({'mine':True})}
    assert ids=={own.id,collaborative.id}
    assert TaskService(db,principal_for_user(admin)).list_tasks({'mine':True})==[]
    assert {t['id'] for t in TaskService(db,principal_for_user(admin)).list_tasks()}=={own.id,owner_only.id,collaborative.id}


def test_mine_default_pending_only_and_explicit_status_allows_own_history(ext_ctx):
    db,admin,alice,*_=ext_ctx
    tasks={status:add(db,admin,status=status) for status in ('todo','in_progress','pending_review','accepted','cancelled','paused','draft')}
    svc=TaskService(db,principal_for_user(alice))
    assert {t['status'] for t in svc.list_tasks({'mine':True})}=={'todo','in_progress','pending_review'}
    assert [t['id'] for t in svc.list_tasks({'mine':True,'status':'accepted'})]==[tasks['accepted'].id]
    assert {t['id'] for t in svc.list_tasks({'mine':True,'status':['accepted','cancelled']})}=={tasks['accepted'].id,tasks['cancelled'].id}


def test_unassigned_requires_explicit_opt_in_and_only_published_todo(ext_ctx):
    db,admin,alice,*_=ext_ctx
    unassigned=add(db,admin,assignee_id=None)
    add(db,admin,status='draft',assignee_id=None)
    add(db,admin,status='in_progress',assignee_id=None)
    svc=TaskService(db,principal_for_user(alice))
    assert svc.list_tasks({'mine':True})==[]
    assert [t['id'] for t in svc.list_tasks({'mine':True,'include_unassigned':True})]==[unassigned.id]


def test_mine_still_requires_current_project_authorization(ext_ctx):
    db,admin,alice,*_=ext_ctx
    task=add(db,admin)
    db.query(ProjectMember).filter_by(project_id=task.project_id,user_id=alice.id).delete();db.commit()
    assert TaskService(db,principal_for_user(alice)).list_tasks({'mine':True})==[]


def test_mine_summary_inherits_execution_filter_without_owner_history_worklogs(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx
    owner_only=add(db,admin,assignee_id=bob.id)
    db.add(TaskOwner(task_id=owner_only.id,user_id=alice.id));db.add(WorkLog(task_id=owner_only.id,user_id=alice.id,work_date='2026-12-07',minutes=60))
    own=add(db,admin);db.commit()
    report=summary(db,principal_for_user(alice),{'mine':True})
    assert [t['id'] for t in report['tasks']]==[own.id]
    assert report['totals']['total']==1
    assert 'worklogs' not in report and 'actual_minutes' not in report['totals']


def test_mine_http_summary_and_exports_match_and_history_is_explicit(api_ctx):
    from io import BytesIO
    from openpyxl import load_workbook
    from task_center.models import User
    c,login,factory,_=api_ctx
    with factory() as db:
        admin=db.get(User,'admin');todo=add(db,admin);done=add(db,admin,status='accepted');other=add(db,admin,assignee_id='bob')
        db.add(TaskOwner(task_id=other.id,user_id='alice'));db.commit()
    login('alice')
    listed=c.get('/api/v1/tasks',params={'mine':'true'});assert listed.status_code==200
    assert [t['id'] for t in listed.json()]==[todo.id]
    report=c.get('/api/v1/reports/summary',params={'mine':'true'});assert report.status_code==200,report.text
    assert [t['id'] for t in report.json()['tasks']]==[todo.id]
    history=c.get('/api/v1/reports/summary',params={'mine':'true','status':'accepted'});assert history.status_code==200
    assert [t['id'] for t in history.json()['tasks']]==[done.id]
    exported=c.get('/api/v1/exports',params={'mine':'true','status':'accepted','format':'xlsx'});assert exported.status_code==200,exported.text
    book=load_workbook(BytesIO(exported.content));rows=list(book['任务明细'].values)
    assert len(rows)==2 and rows[1][0]==done.number


def test_mcp_default_pending_and_explicit_own_history_remain_queryable(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    todo=published_task(mcp_db,title='我的待办')
    done=published_task(mcp_db,title='我的历史')
    with mcp_db['factory']() as db:
        db.get(Task,done['id']).status='accepted';db.commit()
    default=dispatch(mcp_db['token'],'list_my_tasks',{})['data']['items']
    assert [t['id'] for t in default]==[todo['id']]
    history=dispatch(mcp_db['token'],'list_my_tasks',{'status':['accepted']})['data']['items']
    assert [t['id'] for t in history]==[done['id']]
