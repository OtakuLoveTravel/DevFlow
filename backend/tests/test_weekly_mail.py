from copy import deepcopy
import pytest
from sqlalchemy import select
from test_extended import ext_ctx,ext_draft
from test_weekly_enrichment import sample
from task_center.core.security import principal_for_user
from task_center.models import Task,WorkLog,TaskEvent
from task_center.integrations.records import Notification,ReportSnapshot,ReportSubscription


def personal_sample():
    r=sample();r.update(report_type='personal',subject_user_id='alice',subject_user_name='小罗',team_name='研发团队')
    t=next(t for t in r['tasks'] if t['id']=='done')
    t.update(title='修复扫码登录失败',project_name='业务平台',customer_name='甲医院',progress=100,description='扫码成功后登录状态没有刷新',deliveries=[{'created_at':'2026-12-10T02:00:00+00:00','summary':'修复状态同步并通过回归测试'},{'created_at':'2026-12-20T02:00:00+00:00','summary':'未来交付不出现'}],events=[{'action':'progress','created_at':'2026-12-09T02:00:00+00:00','details':{'note':'已定位缓存更新问题'}}])
    t['events'].append(dict(actor_id='alice',action='progress',created_at='2026-12-10T01:00:00Z',
                            details={'note':'完成登录状态修复及真机验证'}))
    next(t for t in r['tasks'] if t['id']=='carry').update(progress=40,project_name='业务平台')
    return r


def test_personal_email_has_actual_work_progress_summary_and_immutable_week():
    from task_center.integrations.weekly_mail import render_weekly_email
    report=personal_sample();before=deepcopy(report)
    body=render_weekly_email(report)
    for text in ['2026-12-07','2026-12-13','修复扫码登录失败','业务平台','甲医院','已完成','100%','40%','完成登录状态修复及真机验证','已定位缓存更新问题','修复状态同步并通过回归测试','个人总结','下周','依赖未就绪']:
        assert text in body,text
    for text in ['历史完成不重复','未来新增不回写历史','未来交付不出现']:
        assert text not in body
    assert report==before


def test_team_email_has_projects_and_each_member_analysis_without_hiding_details():
    from task_center.integrations.weekly_mail import render_weekly_email
    r=personal_sample();r['report_type']='team';r['by_member'].append({'user_id':'bob','name':'乙'})
    body=render_weekly_email(r)
    for text in ['项目进展','成员工作情况','甲','乙','修复扫码登录失败','改进建议']:
        assert text in body


def test_empty_week_and_missing_efficiency_are_honest():
    from task_center.integrations.weekly_mail import render_weekly_email
    r=personal_sample();r['tasks']=[];r['worklogs']=[]
    body=render_weekly_email(r)
    assert '暂无' in body and '工时' not in body
    assert 'nan' not in body.lower() and 'inf%' not in body.lower()


def test_email_does_not_dump_sensitive_metadata_and_only_includes_week_records():
    from task_center.integrations.weekly_mail import render_weekly_email
    r=personal_sample();r['tasks'][1]['fields']={'password':'PRIVATE_DATABASE_PASSWORD'}
    r['tasks'][1]['execution_context']={'local_directory':'PRIVATE_DIRECTORY'}
    r['tasks'][1]['events'].append({'action':'progress','created_at':'2026-12-11T23:00:00+00:00','details':{'note':'AFTER_CUTOFF'}})
    body=render_weekly_email(r)
    assert all(x not in body for x in ['PRIVATE_DATABASE_PASSWORD','PRIVATE_DIRECTORY','AFTER_CUTOFF'])


@pytest.mark.parametrize('kind',['personal','team'])
def test_real_enqueue_uses_detailed_snapshot_and_keeps_dedup(ext_ctx,kind):
    from task_center.extended import weekly_snapshot
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.personal_reporting import deliver_subscription
    db,admin,alice,bob,_,_=ext_ctx
    task=ext_draft(db,admin,title='邮件中的真实任务')
    row=db.get(Task,task['id']);row.status='in_progress';row.progress=60;row.start_date='2026-12-07';row.due_date='2026-12-12'
    db.add(TaskEvent(task_id=row.id,actor_id='alice',action='progress',created_at='2026-12-09T01:00:00Z',
                     details={'note':'已完成接口适配，继续做兼容测试'}));db.commit()
    if kind=='personal':
        result=add_subscription({'team_id':'team'},db,principal_for_user(alice));sub=db.get(ReportSubscription,result['id'])
        deliver_subscription(db,sub,'2026-12-07');deliver_subscription(db,sub,'2026-12-07')
    else:
        weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True)
        weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True)
    notes=list(db.scalars(select(Notification)))
    assert len(notes)==1
    assert '邮件中的真实任务' in notes[0].body and '60%' in notes[0].body
    assert '已完成接口适配，继续做兼容测试' in notes[0].body
    assert notes[0].snapshot_id


@pytest.mark.parametrize('kind',['personal','team','legacy_team'])
def test_actual_outbox_payload_upgrades_old_body_without_resending_or_using_live_changes(ext_ctx,monkeypatch,kind):
    from task_center.extended import weekly_snapshot
    from task_center.report_subscriptions import add_subscription
    from task_center.integrations.personal_reporting import deliver_subscription
    from task_center.integrations.records import MailAccount
    from task_center.models import Team
    from task_center.integrations import mail
    from task_center.core import database
    db,admin,alice,bob,factory,_=ext_ctx
    account=MailAccount(owner_id='admin',email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team'])
    db.add(account);db.flush();db.get(Team,'team').default_mail_account_id=account.id
    t=ext_draft(db,admin,title='快照里的接口改造');row=db.get(Task,t['id']);row.status='in_progress';row.progress=65;row.start_date='2026-12-07'
    db.add_all([
        TaskEvent(task_id=row.id,actor_id='alice',action='progress',created_at='2026-12-09T01:00:00Z',
                  details={'note':'完成业务接口改造'}),
        WorkLog(task_id=row.id,user_id='bob',minutes=30,work_date='2026-12-09',note='另一成员的私有工时说明'),
    ]);db.commit()
    if kind=='personal':
        result=add_subscription({'team_id':'team'},db,principal_for_user(alice));deliver_subscription(db,db.get(ReportSubscription,result['id']),'2026-12-07')
    else:weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True)
    note=db.scalar(select(Notification));note.body='旧的只有数量的正文'
    if kind=='legacy_team':note.snapshot_id=None
    row.title='快照之后修改的标题';db.commit()
    sent=[];monkeypatch.setattr(database,'SessionLocal',factory);monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:sent.append(args))
    mail.process_outbox();mail.process_outbox();db.expire_all()
    assert len(sent)==1
    body=sent[0][-1]
    assert '快照里的接口改造' in body and '65%' in body and '完成业务接口改造' in body
    assert '快照之后修改的标题' not in body and '旧的只有数量的正文' not in body
    if kind=='personal':assert '另一成员的私有工时说明' not in body
    assert db.get(Notification,note.id).status=='sent'


def test_revised_team_queue_checks_the_exact_snapshot_that_will_be_mailed(ext_ctx,monkeypatch):
    from task_center.extended import weekly_snapshot
    from task_center.integrations import mail
    import task_center.integrations.reporting as reporting
    db,admin,_,_,_,_=ext_ctx
    weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True,recalculate=True)
    note=db.scalar(select(Notification));assert note.snapshot_id==report['snapshot_id']
    seen=[]
    def verify(_db,_actor,data):seen.append(data['cutoff'])
    monkeypatch.setattr(reporting,'check_weekly_authorization',verify)
    mail.check_recipient_scope(db,note,admin)
    assert seen==[db.get(ReportSnapshot,note.snapshot_id).data['cutoff']]
    # Using an explicitly wrong snapshot must not silently authorize a base revision.
    note.snapshot_id='missing-snapshot'
    from task_center.core.errors import AppError
    with pytest.raises(AppError):mail.check_recipient_scope(db,note,admin)
