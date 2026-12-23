"""日报与周报独立调度、范围授权、事实及不可变历史。"""
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select

from test_api import api_ctx, make_task
from test_extended import ext_ctx
from task_center import extended
from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import daily_reporting, mail
from task_center.integrations.records import MailAccount, Notification, ReportSnapshot, ReportSubscription
from task_center.models import ProjectMember, Task, TaskEvent, Team, User, WorkLog
from task_center.report_subscriptions import add_subscription, change_subscription, list_subscriptions

DAILY = '/api/v1/reports/daily'
PARAMS = {'team_id': 'team', 'date': '2026-12-11'}


def test_beijing_day_facts_scope_and_frozen_history(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    review, done, planned = [make_task(client)['id'] for _ in range(3)]
    with factory() as db:
        task = db.get(Task, review)
        task.status, task.created_at, task.blocked_reason = 'pending_review', '2026-12-10T15:59:59Z', '待确认'
        task = db.get(Task, done)
        task.created_at, task.status, task.accepted_at = '2026-12-10T16:00:00Z', 'accepted', '2026-12-11T15:59:59Z'
        task = db.get(Task, planned)
        task.status, task.start_date, task.created_at = 'todo', '2026-12-12', '2026-12-11T02:00:00Z'
        db.add_all([
            TaskEvent(task_id=review, actor_id='alice', action='submit', created_at='2026-12-11T00:01:00Z'),
            TaskEvent(task_id=planned, actor_id='alice', action='progress', created_at='2026-12-11T16:00:00Z'),
            WorkLog(task_id=review, user_id='alice', work_date='2026-12-11', minutes=25, note='本人记录'),
            WorkLog(task_id=review, user_id='bob', work_date='2026-12-11', minutes=16, note='其他成员'),
        ])
        db.commit()
    team = dict(PARAMS, report_type='team')
    result = client.post(DAILY+'/generate', json=team)
    assert result.status_code == 200, result.text
    assert 'actual_minutes' not in result.json()['totals']
    assert client.get('/api/v1/reports/weekly/history', params={'team_id':'team'}).json() == []
    login('alice')
    assert client.get(DAILY, params=team).status_code == 403
    assert client.get(DAILY, params=dict(PARAMS, user_id='bob')).status_code == 403
    preview = client.get(DAILY, params=PARAMS).json()
    assert not preview['snapshot'] and 'actual_minutes' not in preview['totals']
    assert '其他成员' not in str(preview)
    assert set(preview['sections']['added']) == {done, planned}
    assert preview['sections']['completed'] == [done]
    for category in ('pending_review', 'blocked', 'carryover', 'progressed'):
        assert preview['sections'][category] == [review]
    assert preview['sections']['next_day'] == [planned]
    saved = client.post(DAILY+'/generate', json=PARAMS).json()
    assert saved['snapshot'] and saved['snapshot_id'] != result.json()['snapshot_id']
    with factory() as db:
        db.get(Task, done).title = '新标题'
        assert not db.scalar(select(Notification))
        db.commit()
    assert client.post(DAILY+'/generate', json=PARAMS).json() == saved
    assert client.get(DAILY, params=dict(PARAMS, snapshot_id=saved['snapshot_id'])).json() == saved
    assert client.get(DAILY, params=dict(PARAMS, snapshot_id=result.json()['snapshot_id'])).status_code == 404
    assert client.get('/api/v1/reports/personal/history', params={'team_id':'team'}).json() == []
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
        db.commit()
    assert client.get(DAILY+'/history', params={'team_id':'team'}).json() == []
    assert client.get(DAILY, params=dict(PARAMS, snapshot_id=saved['snapshot_id'])).status_code in (403, 404)


def test_daily_completion_cutoff_is_inclusive_and_refresh_preserves_snapshot(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    login('admin')
    noon = '2026-12-11T04:00:00+00:00'
    monkeypatch.setattr(daily_reporting, 'now', lambda: noon)
    before, exact, after, accepted_later, date_only, tomorrow = [make_task(client)['id'] for _ in range(6)]
    with factory() as db:
        for tid, stamp in [
            (before, '2026-12-11T03:59:59Z'), (exact, '2026-12-11T12:00:00+08:00'),
            (after, '2026-12-11T04:00:01Z'), (accepted_later, '2026-12-11T02:00:00Z'),
            (date_only, '2026-12-11'), (tomorrow, '2026-12-11T16:00:00Z'),
        ]:
            task = db.get(Task, tid)
            task.status, task.created_at = 'accepted', '2026-12-10T02:00:00Z'
            task.completed_at, task.accepted_at = stamp, None
        # 实际验收时间优先于更早的来源完成时间。该任务同时出现在“新增”中。
        task = db.get(Task, accepted_later)
        task.created_at, task.accepted_at = '2026-12-11T01:00:00Z', '2026-12-11T04:00:00.001Z'
        db.commit()

    team = dict(PARAMS, report_type='team')
    response = client.post(DAILY+'/generate', json=team)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved['cutoff'] == noon
    assert set(saved['sections']['completed']) == {before, exact, date_only}
    assert saved['totals']['completed'] == 3
    assert saved['sections']['added'] == [accepted_later]
    assert next(row for row in saved['tasks'] if row['id'] == accepted_later)['completed_at'] is None
    assert set(client.get(DAILY, params=dict(PARAMS, user_id='alice')).json()['sections']['completed']) == {
        before, exact, date_only,
    }

    monkeypatch.setattr(daily_reporting, 'now', lambda: '2026-12-11T04:00:01Z')
    with factory() as db:
        scope = daily_reporting.DailyScope(db, principal_for_user(db.get(User, 'admin')), 'team', 'team', None)
        updated = scope.report(PARAMS['date'], generate=True, refresh=True)
        db.commit()
    assert set(updated['sections']['completed']) == {before, exact, after, accepted_later, date_only}
    assert updated['revision'] == 2 and updated['supersedes_id'] == saved['snapshot_id']
    assert client.get(DAILY, params=dict(team, snapshot_id=saved['snapshot_id'])).json() == saved


def test_daily_cutoff_applies_to_creation_and_progress_but_keeps_next_day_plans(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    login('admin')
    monkeypatch.setattr(daily_reporting, 'now', lambda: '2026-12-11T04:00:00Z')
    ongoing, future = [make_task(client)['id'] for _ in range(2)]
    with factory() as db:
        for tid, stamp in [(ongoing, '2026-12-11T04:00:00Z'), (future, '2026-12-11T04:00:01Z')]:
            task = db.get(Task, tid)
            task.status, task.created_at, task.due_date = 'in_progress', stamp, '2026-12-12'
        for stamp in ['2026-12-11T12:00:00+08:00', '2026-12-11T04:00:01Z']:
            db.add(TaskEvent(task_id=ongoing, actor_id='alice', action='progress', created_at=stamp))
        db.commit()
    response = client.get(DAILY, params=dict(PARAMS, report_type='team'))
    assert response.status_code == 200, response.text
    report = response.json()
    for section in ('added', 'progressed', 'next_day'):
        assert report['sections'][section] == [ongoing]
    assert report['totals']['total'] == 1
    assert [e['at'] for e in report['tasks'][0]['events']] == ['2026-12-11T12:00:00+08:00']


def test_empty_day_and_invalid_inputs(api_ctx):
    client, login, _, _ = api_ctx
    login('alice')
    result = client.get(DAILY, params=PARAMS)
    assert result.status_code == 200
    assert not any(result.json()['sections'].values())
    for params in ({'date':'2026-02-30'}, {'date':'20261211'}, {'report_type':'invalid'}, {'date':123}):
        assert client.post(DAILY+'/generate', json={**PARAMS, **params}).status_code == 400
    assert client.post('/api/v1/report-subscriptions', json={'team_id':'team','cadence':'hourly'}).status_code == 400


def set_clock(monkeypatch, day, minute=30):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, day, 17, minute, tzinfo=extended.SHANGHAI)
    monkeypatch.setattr(extended, 'datetime', Clock)


def subscribe(db, user, cadence='daily', **values):
    data = add_subscription({'team_id':'team','cadence':cadence, **values}, db, principal_for_user(user))
    row = db.get(ReportSubscription, data['id'])
    row.created_at = '2026-12-11T00:00:00+00:00'
    db.commit()
    return row


def test_schedule_friday_weekend_monday_pause_and_delivery_status(ext_ctx, monkeypatch):
    db, admin, alice, _, _, _ = ext_ctx
    actor = principal_for_user(alice)
    day = subscribe(db, alice)
    week = subscribe(db, alice, 'weekly')
    set_clock(monkeypatch, 11, 29)
    extended._process_subscriptions()
    assert not db.scalar(select(Notification))
    set_clock(monkeypatch, 11)
    extended._process_subscriptions()
    extended._process_subscriptions()
    db.expire_all()
    assert len(list(db.scalars(select(Notification)))) == 2
    assert day.last_day == '2026-12-11' and week.last_week == '2026-12-07'
    data = next(row for row in list_subscriptions(db, actor) if row['id']==day.id)
    assert data['deliveries'][0]['status'] == 'needs_attention'
    assert '发信' in data['deliveries'][0]['error']
    change_subscription(day.id, {'enabled':False}, db, actor)
    set_clock(monkeypatch, 14)
    extended._process_subscriptions()
    assert len(list(db.scalars(select(Notification)))) == 2
    change_subscription(day.id, {'enabled':True}, db, actor)
    extended._process_subscriptions()
    extended._process_subscriptions()
    assert len(list(db.scalars(select(Notification)))) == 3
    assert sorted(db.scalars(select(ReportSnapshot.week_start))) == ['2026-12-07','2026-12-11','2026-12-14']


def sender(db):
    account = MailAccount(owner_id='admin', email='sender@test', smtp_host='smtp.qq.com', status='active', verified_at='2026-12-11', team_ids=['team'])
    db.add(account)
    db.flush()
    db.get(Team,'team').default_mail_account_id = account.id
    db.commit()


@pytest.mark.parametrize('team, cadence', [(False, 'daily'), (True, 'daily'), (True, 'weekly')])
def test_outbox_rechecks_report_authority_and_pause(ext_ctx, monkeypatch, team, cadence):
    db, admin, alice, _, factory, _ = ext_ctx
    sender(db)
    set_clock(monkeypatch, 11)
    sub = subscribe(db, admin, cadence, **({'report_type':'team','recipients':['admin@test']} if team else {'subject_user_ids':['alice']}))
    extended._process_subscriptions()
    db.expire_all()
    note = db.scalar(select(Notification))
    assert note and note.status == 'pending' and note.subscription_id == sub.id
    if team:
        change_subscription(sub.id, {'enabled':False}, db, principal_for_user(admin))
    else:
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
        db.commit()
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', lambda *args, **kwargs: pytest.fail('失效授权不可发信'))
    mail.process_outbox()
    db.expire_all()
    assert note.status == 'needs_attention'


def test_uncertain_daily_not_requeued_after_repeat_or_resume(ext_ctx, monkeypatch):
    db, _, alice, _, factory, _ = ext_ctx
    sender(db)
    set_clock(monkeypatch, 11)
    sub = subscribe(db, alice)
    extended._process_subscriptions()
    sent = []
    def uncertain(*args, **kwargs):
        sent.append(args[-1])
        raise AppError('MAIL_UNCERTAIN', '需核对', 503)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', uncertain)
    mail.process_outbox()
    for enabled in (False, True):
        change_subscription(sub.id, {'enabled':enabled}, db, principal_for_user(alice))
        extended._process_subscriptions()
        mail.process_outbox()
    assert len(sent)==1 and '个人日报' in sent[0] and '次日计划' in sent[0]
    assert db.scalar(select(Notification)).status == 'uncertain'


def test_migration_0019_preserves_existing_weeklies(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location', str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{tmp_path}/old.sqlite3')
    command.upgrade(cfg, '0018')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO report_subscriptions(id,owner_id,team_id,recipients,weekday,time,enabled,last_week,created_at) VALUES ('s','u','t','[]',2,'10:16',0,'2026-12-07','2026-12-11')")
        conn.exec_driver_sql("INSERT INTO report_snapshots(id,snapshot_key,team_id,week_start,cutoff,data,created_by,created_at) VALUES ('snap','key','t','2026-12-07','2026-12-11','{}','u','2026-12-11')")
    command.upgrade(cfg, 'head')
    with engine.connect() as conn:
        assert 'cadence' in conn.exec_driver_sql('SELECT * FROM report_snapshots').keys()
        assert conn.exec_driver_sql('SELECT cadence,weekday,time,enabled,last_week,last_day FROM report_subscriptions').one() == ('weekly',2,'10:16',0,'2026-12-07',None)
        assert conn.exec_driver_sql('SELECT cadence,data FROM report_snapshots').one() == ('weekly','{}')
    engine.dispose()


def test_queue_does_not_disclose_snapshot_body_and_retry_rechecks_route(ext_ctx, monkeypatch):
    db, admin, alice, _, _, _ = ext_ctx
    set_clock(monkeypatch, 11)
    sub = subscribe(db, alice)
    extended._process_subscriptions()
    db.expire_all()
    note = db.scalar(select(Notification))
    assert note.status == 'needs_attention'
    assert not extended.list_notifications(db, principal_for_user(alice))[0].get('body')
    sender(db)
    result = extended.retry_notification(note.id, db, principal_for_user(admin))
    assert result['account_id'] == db.get(Team, 'team').default_mail_account_id
    assert not result.get('body')
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
    note.status = 'needs_attention'
    db.commit()
    with pytest.raises(AppError) as exc:
        extended.retry_notification(note.id, db, principal_for_user(admin))
    assert exc.value.code == 'MAIL_RECIPIENT_SCOPE_CHANGED'
    assert note.status == 'needs_attention'


def test_unauthorized_team_address_cannot_prevent_pausing_and_changing_scope(ext_ctx, monkeypatch):
    db, admin, _, _, _, _ = ext_ctx
    actor = principal_for_user(admin)
    row = subscribe(db, admin, report_type='team', recipients=['admin@test'])
    admin.email = 'other@test'
    db.commit()
    result = change_subscription(row.id, {'enabled':False}, db, actor)
    assert not result['enabled']
    result = change_subscription(row.id, {'report_type':'personal', 'subject_user_ids':['alice']}, db, actor)
    assert not result['recipients']


def test_backfill_skips_weekend_and_ignores_tasks_without_explicit_next_day_plan(ext_ctx, monkeypatch):
    from test_extended import ext_draft
    db, admin, alice, _, _, _ = ext_ctx
    task = db.get(Task, ext_draft(db, admin)['id'])
    task.status, task.created_at, task.start_date, task.due_date = 'todo','2026-12-09',None,'2026-12-30'
    db.commit()
    set_clock(monkeypatch, 14)
    subscribe(db, alice)
    subscribe(db, alice)
    extended._process_subscriptions()
    extended._process_subscriptions()
    snapshots = list(db.scalars(select(ReportSnapshot).order_by(ReportSnapshot.week_start)))
    assert [s.week_start for s in snapshots] == ['2026-12-11','2026-12-14']
    assert len(list(db.scalars(select(Notification)))) == 2
    assert not any(s.data['sections']['next_day'] for s in snapshots)


def test_team_daily_preserves_delivery_version_and_role_attribution(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    tid = make_task(client)['id']
    with factory() as db:
        task = db.get(Task, tid)
        task.status, task.created_at, task.progress = 'pending_review','2026-12-09',100
        db.add(TaskEvent(task_id=tid, actor_id='alice', action='submit', details={'delivery_version':2,'secret':'隐藏字段'}, created_at='2026-12-11'))
        db.add(WorkLog(task_id=tid, user_id='bob', minutes=30, work_date='2026-12-11'))
        db.commit()
    result = client.get(DAILY, params=dict(PARAMS,report_type='team')).json()
    assert result['totals']['completed']==0
    task = result['tasks'][0]
    assert task['events'][0]['delivery_version']==2 and task['events'][0]['actor_name']=='alice'
    assert 'effort' not in task and '隐藏字段' not in str(task)


def test_team_subscription_rechecks_unverified_recipient_and_never_sends_demo(ext_ctx,monkeypatch):
    db, admin, _, _, factory, _ = ext_ctx
    sender(db)
    set_clock(monkeypatch, 11)
    subscribe(db, admin, report_type='team', recipients=['admin@test'])
    extended._process_subscriptions()
    db.expire_all()
    note = db.scalar(select(Notification))
    assert note.status == 'pending'
    admin.email = note.recipient = 'admin@example.local'
    sub = db.get(ReportSubscription,note.subscription_id)
    sub.recipients = [admin.email]
    db.commit()
    monkeypatch.setattr(database,'SessionLocal',factory)
    monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:pytest.fail('演示邮箱不发真实邮件'))
    mail.process_outbox()
    db.expire_all()
    assert note.status == 'needs_attention'


@pytest.mark.parametrize('removed',[False,True])
def test_daily_sender_rechecks_route_and_uses_the_authorized_snapshot(ext_ctx, monkeypatch, removed):
    db, admin, alice, _, factory, _ = ext_ctx
    sender(db)
    set_clock(monkeypatch, 11)
    subscribe(db, alice)
    extended._process_subscriptions()
    note = db.scalar(select(Notification))
    note.body = '不能投递旧正文'
    if removed:
        db.get(Team,'team').default_mail_account_id = None
    db.commit()
    captured = []
    monkeypatch.setattr(database,'SessionLocal',factory)
    monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:captured.append(args[-1]))
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    if removed:
        assert captured == [] and note.status == 'needs_attention'
    else:
        assert len(captured) == 1 and '个人日报' in captured[0] and '不能投递旧正文' not in captured[0]
        assert note.status == 'sent'


def test_personal_daily_mail_groups_work_instead_of_listing_numbers(monkeypatch):
    from copy import deepcopy
    from task_center.integrations.report_delivery import report_email

    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://example.org')
    report = ReportSnapshot(id='snapshot1', team_id='team', subject_user_id='alice',
                            cadence='daily', week_start='2026-12-11', cutoff='2026-12-11T09:30:00Z',
                            data=dict(subject_user_name='陈晨', team_name='研发团队', totals={'actual_minutes': 90},
                                      sections=dict(added=['a', 'b'], completed=['a'], progressed=['a', 'b', 'c', 'e'],
                                                    blocked=['b'], pending_review=['c'], carryover=['b', 'c'],
                                                    next_day=['b', 'd']),
                                      tasks=[
        dict(id='a', number='TC-101', title='修复导出顺序', project_name='数据平台', status='accepted',
             events=[dict(at='2026-12-11T08:00:00Z', action='更新进度', note='单次和批量导出均已通过回归。')]),
        dict(id='b', number='TC-102', title='核对客户样表', project_name='数据平台', status='in_progress',
             progress=60, blocked_reason='缺少脱敏样表', due_date='2026-12-12', events=[
                 dict(at='2026-12-11T08:00:00Z', action='更新进度', note='已比对普通导出'),
                 dict(at='2026-12-11T10:00:00Z', action='更新进度', note='截止后更新')]),
        dict(id='c', number='TC-103', title='更新操作手册', project_name='帮助中心', status='pending_review',
             effort=[dict(user_id='bob', source='manual', note='其他成员记录')]),
        dict(id='d', number='TC-104', title='准备演示', project_name='帮助中心', status='todo'),
        dict(id='e', number='TC-105', title='此前已验收', project_name='帮助中心', status='accepted'),
    ]))
    before = deepcopy(report.data)
    body = report_email(report)
    assert body.index('今日完成') < body.index('修复导出顺序') < body.index('\n待完成\n') < body.index('核对客户样表')
    assert body.index('帮助中心') < body.index('更新操作手册')
    for term in ['单次和批量导出均已通过回归', '已比对普通导出', '缺少脱敏样表', '60%', '2026-12-12',
                 '待验收', '待开始', '次日计划', 'snapshot_id=snapshot1']:
        assert term in body
    english = report_email(report, 'en-US')
    for term in ['Completed today', 'Remaining work', 'Awaiting review', 'Blocked', 'Next day']:
        assert term in english
    assert '90 分钟' not in body and '90 min' not in english
    for text in (body, english):
        for title in ['修复导出顺序', '核对客户样表', '更新操作手册', '准备演示']:
            assert text.count(title) == 1
        for excluded in ['TC-10', '截止后更新', '其他成员记录', '此前已验收']:
            assert excluded not in text
    assert report.data == before


def test_daily_word_export_requires_matching_visible_snapshot(api_ctx):
    from io import BytesIO
    from docx import Document

    client, login, factory, _ = api_ctx
    login('admin')
    tid = make_task(client)['id']
    with factory() as db:
        task = db.get(Task, tid)
        task.title, task.created_at, task.status = '核对列顺序', '2026-12-11T02:00:00Z', 'todo'
        db.commit()
    login('alice')
    saved = client.post(DAILY + '/generate', json=PARAMS).json()
    url = '/api/v1/reports/stage/export'
    params = dict(PARAMS, cadence='daily', format='docx')
    assert client.get(url, params=params).status_code == 400
    params['snapshot_id'] = saved['snapshot_id']
    response = client.get(url, params=params)
    assert response.status_code == 200
    assert '核对列顺序' in '\n'.join(p.text for p in Document(BytesIO(response.content)).paragraphs)
    assert client.get(url, params=dict(params, format='xlsx')).status_code == 400
    assert client.get(url, params=dict(params, date='2026-12-12')).status_code == 404
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
        db.commit()
    assert client.get(url, params=params).status_code == 403
