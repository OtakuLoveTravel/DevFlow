from sqlalchemy import select
from test_extended import ext_ctx,ext_draft
from test_mcp import mcp_db,published_task
from task_center.models import Task,TaskOwner,ProjectMember,User
from task_center.services import TaskService
from task_center.core.security import principal_for_user


def test_multiple_owners_and_designated_acceptor_get_pending_acceptance_only(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx
    owned=ext_draft(db,admin,title='本人负责待验收');o=db.get(Task,owned['id']);o.status='pending_review';o.assignee_id='bob';o.acceptor_id='admin';db.add(TaskOwner(task_id=o.id,user_id='alice'))
    acceptance=ext_draft(db,admin,title='指定本人验收');a=db.get(Task,acceptance['id']);a.status='pending_review';a.assignee_id='bob';a.acceptor_id='alice'
    ongoing=ext_draft(db,admin,title='仅负责仍在进行');g=db.get(Task,ongoing['id']);g.status='in_progress';g.assignee_id='bob';db.add(TaskOwner(task_id=g.id,user_id='alice'))
    other=ext_draft(db,admin,title='无关待验收');n=db.get(Task,other['id']);n.status='pending_review';n.assignee_id='bob';n.acceptor_id='admin';db.commit()
    service=TaskService(db,principal_for_user(alice));rows=service.list_tasks({'mine':True})
    assert {t['id'] for t in rows}=={o.id,a.id}
    assert all('accept' in t['allowed_actions'] for t in rows)
    o.status='accepted';a.status='accepted';db.commit()
    assert service.list_tasks({'mine':True})==[]


def test_pending_acceptance_requires_project_authorization_and_does_not_expand_mcp(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    import pytest
    t=published_task(mcp_db,title='负责人不等于执行成员')
    with mcp_db['factory']() as db:
        task=db.get(Task,t['id']);task.status='pending_review';task.assignee_id='admin';task.acceptor_id='alice';db.commit()
        actor=principal_for_user(db.get(User,'alice'))
        assert t['id'] in {r['id'] for r in TaskService(db,actor).list_tasks({'mine':True})}
    assert dispatch(mcp_db['token'],'list_my_tasks',{'status':['pending_review']})['data']['items']==[]
    with pytest.raises(AppError):dispatch(mcp_db['token'],'get_task',{'task_id':t['id']})
    with mcp_db['factory']() as db:
        db.query(ProjectMember).filter_by(project_id='p1',user_id='alice').delete();db.commit()
        assert TaskService(db,actor).list_tasks({'mine':True})==[]


def test_task_center_related_scope_and_my_history_show_past_work_without_write_power(ext_ctx):
    from task_center.models import WorkLog,TaskEvent,Delivery
    db,admin,alice,bob,*_=ext_ctx
    created=ext_draft(db,admin,title='我提出的');c=db.get(Task,created['id']);c.created_by='alice';c.assignee_id='bob';c.status='todo'
    worked=ext_draft(db,admin,title='我做完后已改派');w=db.get(Task,worked['id']);w.status='accepted';w.assignee_id='bob';w.acceptor_id='admin';db.add(WorkLog(task_id=w.id,user_id='alice',work_date='2026-12-14',minutes=30))
    other=ext_draft(db,admin,title='别人的任务');o=db.get(Task,other['id']);o.status='todo';o.assignee_id='bob';db.commit()
    svc=TaskService(db,principal_for_user(alice))
    assert svc.list_tasks({'mine':True})==[]
    assert {r['id'] for r in svc.list_tasks({'mine':True,'mine_history':True})}=={w.id}
    assert {r['id'] for r in svc.list_tasks({'task_scope':'related'})}=={c.id,w.id}
    assert svc.get_task(w.id)['has_my_execution_history'] is True
    assert svc.can_access(w,write=True) is False
    db.query(ProjectMember).filter_by(project_id=w.project_id,user_id='alice').delete();db.commit()
    assert svc.list_tasks({'mine':True,'mine_history':True})==[]


def test_report_and_export_filters_match_task_center_and_my_history(ext_ctx):
    from task_center.integrations.reporting import summary
    from task_center.models import WorkLog
    db,admin,alice,bob,*_=ext_ctx
    own=ext_draft(db,admin,title='我提出的统计项');row=db.get(Task,own['id']);row.created_by='alice';row.assignee_id='bob';row.status='todo'
    completed=ext_draft(db,admin,title='我的历史完成');history=db.get(Task,completed['id']);history.assignee_id='bob';history.status='accepted';history.completed_at='2026-12-14';db.add(WorkLog(task_id=history.id,user_id='alice',work_date='2026-12-14',minutes=10))
    unrelated=ext_draft(db,admin,title='无关');db.get(Task,unrelated['id']).status='todo';db.get(Task,unrelated['id']).assignee_id='bob';db.commit()
    actor=principal_for_user(alice)
    report=summary(db,actor,{'task_scope':'related'})
    assert {r['id'] for r in report['tasks']}=={row.id,history.id}
    report=summary(db,actor,{'mine':True,'mine_history':True})
    assert [r['id'] for r in report['tasks']]==[history.id]

def test_personal_assignment_does_not_require_an_agent_decision(mcp_db):
    from task_center.inbox import get_notifications
    task=published_task(mcp_db,title='普通任务',human_confirm=False,due_date='2099-12-31')
    with mcp_db['factory']() as db:
        data=get_notifications(db,mcp_db['alice'])
        assert {row['kind'] for row in data['items'] if row.get('task_id')==task['id']}=={'assigned'}
        assert 'set_ai_execution' in TaskService(db,mcp_db['alice']).get_task(task['id'])['allowed_actions']
