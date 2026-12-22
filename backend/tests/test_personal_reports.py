"""个人周报：权限、隐私、批量订阅、不可变快照及发送前复核。"""
import pytest
from sqlalchemy import select, func
from test_extended import ext_ctx, ext_draft
from test_api import api_ctx
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.models import Task, WorkLog, ProjectMember, TeamMember, Team
from task_center.integrations.records import ReportSnapshot, Notification, MailAccount


def test_personal_snapshot_isolated_immutable_and_private(ext_ctx):
    from task_center.integrations.personal_reporting import personal_snapshot
    db,admin,alice,bob,_,_=ext_ctx
    task=ext_draft(db,admin); db.get(Task,task['id']).status='todo'
    db.add_all([WorkLog(task_id=task['id'],user_id='alice',minutes=15,work_date='2026-12-11',note='甲私有'),WorkLog(task_id=task['id'],user_id='bob',minutes=99,work_date='2026-12-11',note='乙私有')]);db.commit()
    report=personal_snapshot(db,principal_for_user(admin),'team','alice','2026-12-11',True)
    assert report['report_type']=='personal' and report['subject_user_id']=='alice'
    assert 'actual_minutes' not in report['totals'] and '甲私有' not in str(report)
    assert '乙私有' not in str(report)
    db.get(Task,task['id']).title='后续标题';db.commit()
    assert personal_snapshot(db,principal_for_user(alice),'team','alice','2026-12-07')['tasks'][0]['title']==task['title']
    other=personal_snapshot(db,principal_for_user(admin),'team','bob','2026-12-07',True)
    assert other['snapshot_id']!=report['snapshot_id']
    assert db.scalar(select(func.count()).select_from(Notification))==0


def test_self_subscription_and_manager_batch_are_authorized(ext_ctx):
    from task_center.report_subscriptions import add_subscription, change_subscription, list_subscriptions
    db,admin,alice,bob,_,_=ext_ctx
    own=add_subscription({'team_id':'team'},db,principal_for_user(alice))
    assert own['report_type']=='personal' and own['subject_user_ids']==['alice']
    with pytest.raises(AppError) as error:
        add_subscription({'team_id':'team','subject_user_ids':['bob']},db,principal_for_user(alice))
    assert error.value.code=='FORBIDDEN'
    with pytest.raises(AppError):
        add_subscription({'team_id':'team','report_type':'personal','recipients':['admin@test']},db,principal_for_user(admin))
    batch=add_subscription({'team_id':'team','subject_user_ids':['alice','bob']},db,principal_for_user(admin))
    assert batch['subject_user_ids']==['alice','bob']
    assert len(list_subscriptions(db,principal_for_user(admin)))==2
    legacy=add_subscription({'team_id':'team','recipients':['admin@test']},db,principal_for_user(admin))
    assert legacy['report_type']=='team'


def test_personal_delivery_dedup_and_dequeue_reauthorization(ext_ctx,monkeypatch):
    from task_center.integrations.personal_reporting import deliver_subscription
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.mail import check_recipient_scope
    from task_center.integrations.records import ReportSubscription
    db,admin,alice,bob,_,_=ext_ctx
    account=MailAccount(owner_id='admin',email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']);db.add(account);db.flush();db.get(Team,'team').default_mail_account_id=account.id;db.commit()
    result=add_subscription({'team_id':'team','subject_user_ids':['alice','bob']},db,principal_for_user(admin));sub=db.get(ReportSubscription,result['id'])
    deliver_subscription(db,sub,'2026-12-07');deliver_subscription(db,sub,'2026-12-07')
    notes=list(db.scalars(select(Notification)))
    assert len(notes)==2 and {n.recipient for n in notes}=={'a@test','b@test'}
    assert next(n for n in notes if n.recipient_user_id=='bob').status=='needs_attention'
    assert '验证' in sub.last_error
    own=next(n for n in notes if n.recipient_user_id=='alice')
    check_recipient_scope(db,own,alice)
    sub.enabled=False;db.commit()
    with pytest.raises(AppError) as error:check_recipient_scope(db,own,alice)
    assert error.value.code=='MAIL_RECIPIENT_SCOPE_CHANGED'


def test_source_completed_at_counts_without_invented_acceptance(ext_ctx):
    from task_center.integrations.reporting import summary
    db,admin,alice,_,_,_=ext_ctx
    task=ext_draft(db,admin);row=db.get(Task,task['id']);row.status='accepted';row.completed_at='2026-12-11';row.accepted_at=None;row.start_date='2026-12-11';row.due_date='2026-12-11';row.estimated_minutes=480;db.commit()
    report=summary(db,principal_for_user(admin),{'start':'2026-12-07','end':'2026-12-14'})
    assert report['totals']['accepted_in_period']==1
    assert report['totals']['on_time_rate']==100
    assert not any(key.endswith('_minutes') for key in report['totals'])
    assert report['tasks'][0]['accepted_at'] is None


@pytest.mark.parametrize('body',[{'weekday':True},{'weekday':-1},{'time':None},{'time':'24:00'},{'enabled':'yes'},{'subject_user_ids':[]},{'subject_user_ids':'alice'},{'subject_user_ids':[None]},{'report_type':'other'}])
def test_subscription_invalid_inputs_are_rejected_without_writes(ext_ctx,body):
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.records import ReportSubscription
    db,admin,_,_,_,_=ext_ctx
    with pytest.raises(AppError) as error:add_subscription(dict(team_id='team',**body),db,principal_for_user(admin))
    assert error.value.code=='VALIDATION_ERROR'
    assert db.scalar(select(func.count()).select_from(ReportSubscription))==0


def test_project_manager_personal_scope_is_intersection(ext_ctx):
    from task_center.integrations.personal_reporting import personal_snapshot
    from task_center.models import Project, ProjectTeam
    db,admin,alice,bob,_,_=ext_ctx
    db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')).role='manager'
    db.add(Project(id='other',name='另一项目'));db.flush()
    db.add_all([ProjectTeam(project_id='other',team_id='team'),ProjectMember(project_id='other',user_id='bob')]);db.commit()
    first=ext_draft(db,admin);db.get(Task,first['id']).assignee_id='bob';db.get(Task,first['id']).status='todo'
    second=ext_draft(db,admin);db.get(Task,second['id']).project_id='other';db.get(Task,second['id']).assignee_id='bob';db.get(Task,second['id']).status='todo';db.commit()
    limited=personal_snapshot(db,principal_for_user(alice),'team','bob','2026-12-07',True)
    assert [t['id'] for t in limited['tasks']]==[first['id']]
    complete=personal_snapshot(db,principal_for_user(bob),'team','bob','2026-12-07',True)
    assert len(complete['tasks'])==2 and limited['snapshot_id']!=complete['snapshot_id']
    db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')).role='member';db.commit()
    with pytest.raises(AppError) as error:personal_snapshot(db,principal_for_user(alice),'team','bob','2026-12-07')
    assert error.value.code=='FORBIDDEN'


def test_personal_filter_cannot_read_other_members_private_logs(ext_ctx):
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx
    with pytest.raises(AppError) as error:summary(db,principal_for_user(alice),{'personal_user_id':'bob'})
    assert error.value.code=='FORBIDDEN'


def test_blocked_missing_email_recovers_but_uncertain_never_requeues(ext_ctx):
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.personal_reporting import deliver_subscription
    from task_center.integrations.records import ReportSubscription
    db,admin,alice,_,_,_=ext_ctx
    alice.email=None;db.commit()
    result=add_subscription({'team_id':'team'},db,principal_for_user(alice));sub=db.get(ReportSubscription,result['id'])
    deliver_subscription(db,sub,'2026-12-07')
    note=db.scalar(select(Notification));assert note.status=='needs_attention' and '配置' in note.error
    account=MailAccount(owner_id='admin',email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']);db.add(account);db.flush();db.get(Team,'team').default_mail_account_id=account.id;alice.email='a@test';alice.email_verified=True;db.commit()
    deliver_subscription(db,sub,'2026-12-07');assert note.status=='pending' and sub.status=='active'
    note.status='uncertain';note.error='发送结果不确定';db.commit()
    deliver_subscription(db,sub,'2026-12-07');assert note.status=='uncertain' and sub.status=='blocked'


def test_report_display_time_is_shanghai_seconds_and_preserves_dates():
    from task_center.integrations.reporting import display_time
    assert display_time('2026-12-11T01:02:03.123456+00:00')=='2026-12-11 09:02:03'
    assert display_time('2026-12-11')=='2026-12-11'
    assert display_time(None)==''


def test_http_personal_preview_generate_export_and_subscription(api_ctx):
    from io import BytesIO
    from openpyxl import load_workbook
    from docx import Document
    client,login,factory,_=api_ctx
    login('alice')
    params={'team_id':'team','user_id':'alice','week_start':'2026-12-07'}
    preview=client.get('/api/v1/reports/personal',params=params)
    assert preview.status_code==200 and preview.json()['snapshot'] is False
    missing=client.get('/api/v1/reports/personal/export',params=params)
    assert missing.status_code==404
    subscription=client.post('/api/v1/report-subscriptions',json={'team_id':'team'})
    assert subscription.status_code==200 and subscription.json()['subject_user_ids']==['alice']
    denied=client.get('/api/v1/reports/personal',params=dict(params,user_id='bob'))
    assert denied.status_code==403
    report=client.post('/api/v1/reports/personal/generate',json=params)
    assert report.status_code==200 and report.json()['snapshot'] is True
    excel=client.get('/api/v1/reports/personal/export',params=dict(params,format='xlsx'))
    word=client.get('/api/v1/reports/personal/export',params=dict(params,format='docx'))
    assert excel.status_code==200 and word.status_code==200
    assert load_workbook(BytesIO(excel.content))['统计汇总']['A1'].value=='研发任务中心统计'
    assert any('报告成员' in p.text for p in Document(BytesIO(word.content)).paragraphs)


def test_team_explicit_empty_recipients_does_not_enqueue(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,_,_,_,_=ext_ctx
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    assert report['snapshot'] is True
    assert db.scalar(select(func.count()).select_from(Notification))==0


def test_personal_history_lists_only_authorized_subject(api_ctx):
    client,login,_,_=api_ctx;login('alice')
    for week in ('2026-11-30','2026-12-07'):
        assert client.post('/api/v1/reports/personal/generate',json={'team_id':'team','week_start':week}).status_code==200
    history=client.get('/api/v1/reports/personal/history',params={'team_id':'team'})
    assert history.status_code==200
    assert [row['week_start'] for row in history.json()]==['2026-12-07','2026-11-30']
    assert client.get('/api/v1/reports/personal/history',params={'team_id':'team','user_id':'bob'}).status_code==403


def test_scheduler_personal_batch_queues_once_without_smtp(ext_ctx,monkeypatch):
    from datetime import datetime
    from task_center import extended
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.records import ReportSubscription
    db,admin,alice,bob,_,_=ext_ctx
    class FixedDateTime(datetime):
        @classmethod
        def now(cls,tz=None):return cls(2026,12,11,18,0,tzinfo=extended.SHANGHAI)
    monkeypatch.setattr(extended,'datetime',FixedDateTime)
    result=add_subscription({'team_id':'team','subject_user_ids':['alice','bob']},db,principal_for_user(admin))
    sub=db.get(ReportSubscription,result['id']);sub.created_at='2026-12-11T00:00:00+00:00';db.commit()
    extended._process_subscriptions();extended._process_subscriptions();db.expire_all()
    assert db.scalar(select(func.count()).select_from(Notification))==2
    assert db.scalar(select(func.count()).select_from(ReportSnapshot))==2
    assert db.get(ReportSubscription,sub.id).last_week=='2026-12-07'


@pytest.mark.parametrize('change',['owner_inactive','subject_inactive','email_changed','project_revoked','disabled'])
def test_personal_outbox_checks_authorization_and_email_independently_of_login(ext_ctx,monkeypatch,change):
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.personal_reporting import deliver_subscription
    from task_center.integrations.records import ReportSubscription
    from task_center.integrations import mail
    from task_center.core import database
    db,admin,alice,bob,factory,_=ext_ctx
    account=MailAccount(owner_id='admin',email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']);db.add(account);db.flush();db.get(Team,'team').default_mail_account_id=account.id;db.commit()
    result=add_subscription({'team_id':'team','subject_user_ids':['alice']},db,principal_for_user(admin));sub=db.get(ReportSubscription,result['id']);deliver_subscription(db,sub,'2026-12-07')
    if change=='owner_inactive':admin.active=False
    elif change=='subject_inactive':alice.active=False
    elif change=='email_changed':alice.email='changed@test'
    elif change=='project_revoked':db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')))
    else:sub.enabled=False
    db.commit();monkeypatch.setattr(database,'SessionLocal',factory)
    monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:None)
    mail.process_outbox();db.expire_all()
    expected='sent' if change in ('owner_inactive','subject_inactive') else 'needs_attention'
    assert db.scalar(select(Notification)).status==expected
    if expected=='sent':
        deliver_subscription(db,sub,'2026-12-14')
        mail.process_outbox();db.expire_all()
        assert list(db.scalars(select(Notification.status)))==['sent','sent']


@pytest.mark.parametrize('email',[None,'','   '])
def test_team_missing_default_manager_email_keeps_snapshot_with_warning(ext_ctx,email):
    from task_center.extended import weekly_snapshot
    db,admin,_,_,_,_=ext_ctx;admin.email=email;db.commit()
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',generate=True)
    assert report['snapshot'] is True
    assert '邮箱' in report['delivery_warning'] and '未' in report['delivery_warning']
    assert db.scalar(select(func.count()).select_from(Notification))==0
    assert db.scalar(select(func.count()).select_from(ReportSnapshot))==1


@pytest.mark.parametrize('recipients',[[None],[''],['bad-email'],[123],'admin@test',{'email':'admin@test'}])
def test_team_invalid_explicit_recipients_are_business_errors(ext_ctx,recipients):
    from task_center.extended import weekly_snapshot
    db,admin,_,_,_,_=ext_ctx
    with pytest.raises(AppError) as error:
        weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',recipients,True)
    assert error.value.code=='VALIDATION_ERROR'
    assert db.scalar(select(func.count()).select_from(Notification))==0


def test_http_team_explicit_null_recipient_is_rejected(api_ctx):
    client,login,_,_=api_ctx;login('admin')
    result=client.post('/api/v1/reports/weekly/generate',json={'team_id':'team','week_start':'2026-12-07','recipients':None})
    assert result.status_code==400 and result.json()['code']=='VALIDATION_ERROR'
