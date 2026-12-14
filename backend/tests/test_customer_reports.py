"""客户筛选贯穿任务明细、历史工时、导出及邮件收件人。"""
from io import BytesIO

import pytest
from sqlalchemy import select
from openpyxl import load_workbook
from test_api import api_ctx
from test_extended import ext_ctx, ext_draft
from task_center.models import Customer, ProjectCustomer, Task, User, Team, WorkLog
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.services import TaskService


def customer_tasks(db, admin):
    db.add_all([Customer(id='c1',name='甲客户'),Customer(id='c2',name='乙客户')]);db.flush()
    db.add_all([ProjectCustomer(project_id='project',customer_id='c1'),ProjectCustomer(project_id='project',customer_id='c2')]);db.commit()
    ids=[]
    for index,customer in enumerate(('c1','c2')):
        task=ext_draft(db,admin,'客户任务'+customer)
        row=db.get(Task,task['id']);row.customer_id=customer;row.status='todo';row.start_date='2026-12-11';row.due_date='2026-12-11';row.estimated_minutes=(index+1)*60;db.commit()
        db.add(WorkLog(task_id=row.id,user_id='alice',minutes=(index+1)*15,work_date='2026-12-11',note='历史工时'));db.commit()
        ids.append(row.id)
    return ids


def test_report_customer_filter_covers_personal_history_and_summary(ext_ctx):
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx;ids=customer_tasks(db,admin)
    result=summary(db,principal_for_user(admin),{'customer_id':'c1'})
    assert [t['id'] for t in result['tasks']]==[ids[0]]
    assert result['totals']['actual_minutes']==15
    assert result['by_customer']==[{'customer_id':'c1','name':'甲客户','tasks':1,'accepted':0,'progress':0.0,'planned_minutes':240,'actual_minutes':15}]
    for ident in ids:db.get(Task,ident).assignee_id='bob'
    db.commit()
    own=summary(db,principal_for_user(alice),{'customer_id':'c1'})
    assert [task['id'] for task in own['tasks']]==[ids[0]]
    assert own['totals']['actual_minutes']==15
    assert own['by_customer'][0]['actual_minutes']==15
    assert own['by_customer'][0]['tasks']==1


def test_selected_export_cannot_ignore_customer_filter(ext_ctx):
    from task_center.extended import _export_report
    db,admin,_,_,_,_=ext_ctx;ids=customer_tasks(db,admin)
    with pytest.raises(AppError) as error:
        _export_report(db,principal_for_user(admin),{'customer_id':'c1','task_ids':[ids[1]]})
    assert error.value.code=='NOT_FOUND'


def test_http_reports_exports_and_project_progress_filter_customer(api_ctx):
    from test_api import make_task
    c,login,factory,_=api_ctx;login('admin')
    with factory() as db:
        db.add_all([Customer(id='c1',name='甲客户'),Customer(id='c2',name='乙客户')]);db.flush()
        db.add_all([ProjectCustomer(project_id='project',customer_id='c1'),ProjectCustomer(project_id='project',customer_id='c2')]);db.commit()
    ids=[]
    for customer in ('c1','c2'):
        task=make_task(c);ids.append(task['id'])
        with factory() as db:
            row=db.get(Task,task['id']);row.customer_id=customer;row.status='todo';db.commit()
    assert c.get('/api/v1/reports/summary',params={'customer_id':'c1'}).json()['totals']['total']==1
    progress=c.get('/api/v1/projects/project/progress',params={'customer_id':'c1'}).json()
    assert [t['id'] for t in progress['tasks']]==[ids[0]]
    assert progress['tasks'][0]['created_at']
    assert 'description' not in progress['tasks'][0]
    book=load_workbook(BytesIO(c.get('/api/v1/exports',params={'customer_id':'c1'}).content))
    assert book['任务明细'].max_row==2
    assert '客户' in next(book['任务明细'].values)
    assert list(book['客户汇总'].values)[1][0]=='甲客户'


@pytest.mark.parametrize('email,verified',[('new@test',True),(None,True),('a@test',False)])
def test_mail_outbox_rejects_changed_missing_or_unverified_address(ext_ctx,monkeypatch,email,verified):
    from task_center.integrations import mail
    from task_center.integrations.records import MailAccount,Notification
    from task_center.core import database
    db,admin,alice,_,factory,_=ext_ctx
    account=MailAccount(owner_id='admin',email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']);db.add(account);db.flush();db.get(Team,'team').default_mail_account_id=account.id;db.commit()
    task=ext_draft(db,admin);TaskService(db,principal_for_user(admin)).action(task['id'],'publish',{'expected_version':1})
    alice.email=email;alice.email_verified=verified;db.commit()
    monkeypatch.setattr(database,'SessionLocal',factory)
    def forbidden_send(*args):pytest.fail('不得向不再绑定的地址发信')
    monkeypatch.setattr(mail,'send_message',forbidden_send)
    mail.process_outbox();db.expire_all()
    note=db.scalar(select(Notification).where(Notification.task_id==task['id']))
    assert note.status=='needs_attention'


def test_shared_report_does_not_embed_creator_private_directory(ext_ctx):
    from task_center.integrations.reporting import summary
    from task_center.models import UserWorkspace
    db,admin,_,_,_,_=ext_ctx
    task=ext_draft(db,admin)
    db.add(UserWorkspace(user_id='admin',project_id='project',customer_key='',local_directory='/private/maintainer/workspace'))
    db.commit()
    report=summary(db,principal_for_user(admin),{'task_ids':[task['id']]})
    assert '/private/maintainer/workspace' not in str(report)
