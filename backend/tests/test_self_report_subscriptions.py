"""本人订阅、自然月调度、旧订阅隔离和投递前复核。仅使用隔离库和模拟邮件。"""
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, select

from test_api import api_ctx
from test_daily_reports import sender, subscribe
from test_extended import ext_ctx, ext_draft
from task_center import extended
from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import mail
from task_center.integrations.records import Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.report_delivery import deliver_period, due_periods
from task_center.models import Project, ProjectMember, ProjectTeam, Task, Team, TeamMember, User
from task_center.report_subscriptions import add_subscription, change_subscription, list_subscriptions


PATH = '/api/v1/report-subscriptions'
BODY = {'self_service': True, 'team_id': 'team', 'report_type': 'personal', 'cadence': 'monthly'}


def test_self_http_only_binds_verified_owner_and_is_idempotent(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    assert client.get(PATH + '/options').json() == {'personal_team_ids': ['team'], 'team_ids': []}
    assert client.post(PATH, json=BODY).json()['code'] == 'RECIPIENT_UNVERIFIED'
    with factory() as db:
        user = db.get(User, 'alice')
        user.email, user.email_verified = 'inbox@example.test', True
        db.commit()
    assert client.post(PATH, json=dict(BODY, report_type='team')).status_code == 403
    for field, value in (('owner_id', 'bob'), ('subject_user_ids', ['bob']), ('recipients', ['bob@test']),
                         ('recipient_user_id', 'bob'), ('user_id', 'bob'), ('email', 'other@test')):
        assert client.post(PATH, json=dict(BODY, **{field: value})).status_code == 403
    for field, value in (('month_day', -1), ('month_day', 32), ('month_day', True),
                         ('month_day', '1'), ('self_service', 1), ('time', '24:00')):
        assert client.post(PATH, json=dict(BODY, **{field: value})).status_code == 400
    row = client.post(PATH, json=BODY).json()
    assert row['self_service'] and row['owner_id'] == 'alice' and row['subject_user_ids'] == ['alice']
    assert row['status'] == 'blocked' and '发信' in row['last_error']
    assert row['month_day'] == 0 and row['last_month'] is None and row['recipients'] == []
    assert client.post(PATH, json=BODY).json()['id'] == row['id']
    assert client.post(PATH, json=dict(BODY, month_day=3)).status_code == 409
    url = PATH + '/' + row['id']
    for data in ({'self_service': False}, {'recipients': ['bob@test']}, {'subject_user_ids': ['bob']}):
        assert client.patch(url, json=data).status_code == 403
    assert client.patch(url, json={'month_day': 15}).json()['month_day'] == 15
    login('admin')
    assert client.get(PATH).json() == []
    assert client.patch(url, json={'enabled': False}).status_code == 404
    assert client.get(PATH + '/options').json()['team_ids'] == ['team']
    with factory() as db:
        assert db.query(ReportSubscription).count() == 1
        assert db.get(ReportSubscription, row['id']).enabled


@pytest.mark.parametrize('day,when,expected', [
    (0, '2027-01-31T09:29:59Z', ['2026-12-01']),
    (0, '2027-01-31T09:30:00Z', ['2026-12-01', '2027-01-01']),
    (31, '2027-02-28T09:30:00Z', ['2026-12-01', '2027-01-01', '2027-02-01']),
    (5, '2027-02-05T09:30:00Z', ['2027-01-01', '2027-02-01']),
])
def test_monthly_due_in_shanghai_skips_pre_subscription_dates(day, when, expected):
    sub = ReportSubscription(cadence='monthly', created_at='2026-12-05T16:01:00Z',
                             time='17:30', month_day=day, self_service=True, status='active')
    assert list(due_periods(sub, datetime.fromisoformat(when))) == expected


def test_leap_year_pause_recovery_and_failed_month():
    sub = ReportSubscription(cadence='monthly', created_at='2027-01-01T00:00:00Z', resumed_on='2028-02-10',
                             time='17:30', month_day=31, self_service=True, status='active', last_month='2027-01-01')
    assert list(due_periods(sub, datetime.fromisoformat('2028-02-28T09:30:00Z'))) == []
    now = datetime.fromisoformat('2028-03-31T09:30:00Z')
    assert list(due_periods(sub, now)) == ['2028-02-01', '2028-03-01']
    sub.last_month = '2028-02-01'
    assert list(due_periods(sub, now)) == ['2028-03-01']
    sub.status = 'blocked'
    assert list(due_periods(sub, now)) == ['2028-02-01', '2028-03-01']


def test_0021_preserves_legacy_subscriptions_and_refuses_unsafe_downgrade(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location', str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{tmp_path}/subscriptions.sqlite3')
    command.upgrade(cfg, '0020')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as conn:
        for ident in ('s1', 's2'):
            conn.exec_driver_sql("""
                INSERT INTO report_subscriptions(id,owner_id,team_id,recipients,weekday,time,enabled,last_week,created_at)
                VALUES (?,'u','t','["manager@test"]',2,'10:16',0,'2026-12-07','2026-12-11')
                """, (ident,))
    command.upgrade(cfg, '0021')
    with engine.begin() as conn:
        assert conn.exec_driver_sql("""
            SELECT self_service,month_day,last_month,recipients,weekday,time,enabled,last_week
            FROM report_subscriptions
        """).all() == [(0, 0, None, '["manager@test"]', 2, '10:16', 0, '2026-12-07')] * 2
        conn.exec_driver_sql("UPDATE report_subscriptions SET self_service=1 WHERE id='s1'")
    with pytest.raises(RuntimeError, match='自助订阅'):
        command.downgrade(cfg, '0020')
    engine.dispose()


@pytest.fixture
def delivery(ext_ctx, monkeypatch):
    db, admin, alice, _, factory, _ = ext_ctx
    sender(db)
    sent = []
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', lambda *args, **kwargs: sent.append(args[1:]))
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://devflow.example.test')

    def process():
        mail.process_outbox()
        db.expire_all()

    return db, admin, alice, process, sent


@pytest.mark.parametrize('report_type', ['personal', 'team'])
@pytest.mark.parametrize('cadence,period', [('daily', '2026-12-11'), ('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_mail_binds_current_user_and_original_snapshot(delivery, report_type, cadence, period):
    db, admin, alice, process, sent = delivery
    user = alice if report_type == 'personal' else admin
    task = db.get(Task, ext_draft(db, admin, title='分析报告中的工作')['id'])
    task.status, task.progress, task.start_date = 'in_progress', 60, '2026-12-07'
    task.blocked_reason = '等待接口授权'
    db.commit()
    sub = subscribe(db, user, cadence, self_service=True, report_type=report_type)
    actor = principal_for_user(user)
    # 创建后、首次排队前完成邮箱换绑，投递直接使用新邮箱。
    user.email = 'current@example.test'
    db.commit()
    deliver_period(db, sub, period)
    deliver_period(db, sub, period)
    note = db.scalar(select(Notification))
    assert note.status == 'pending' and note.recipient == user.email and note.recipient_user_id == user.id
    assert note.snapshot_id and not extended.list_notifications(db, actor)[0].get('body')
    assert db.query(Notification).count() == db.query(ReportSnapshot).count() == 1
    assert list_subscriptions(db, actor)[0]['deliveries'][0]['period'] == period
    note.body = '旧队列中的无效正文'
    task.title = '快照保存后的最新标题'
    db.commit()
    process()
    deliver_period(db, sub, period)
    process()
    assert note.status == 'sent' and len(sent) == 1
    address, subject, body = sent[0]
    assert address == user.email
    assert '旧队列中的无效正文' not in body and '快照保存后的最新标题' not in body
    urls = [urlsplit(line) for line in body.splitlines() if line.startswith('https://')]
    assert [url.path for url in urls] == ['/reports', '/api/v1/reports/stage/export']
    for url in urls:
        assert url.netloc == 'devflow.example.test'
        query = parse_qs(url.query)
        assert query['date'] == [period] and query['snapshot_id'] == [note.snapshot_id]
        assert query['report_type'] == [report_type] and query['cadence'] == [cadence]
        assert query.get('user_id') == ([user.id] if report_type == 'personal' else None)
        if url.path.endswith('/export'):
            assert query['format'] == ['docx']
    if cadence == 'monthly':
        assert sub.last_month == period and not sub.last_day and not sub.last_week
        assert '月报' in subject and '月报' in body
        assert all(part in body for part in ('分析报告中的工作', '等待接口授权', '60%', '项目', '下月'))
    with pytest.raises(AppError) as error:
        extended.retry_notification(note.id, db, actor)
    assert error.value.code == 'INVALID_TRANSITION'


@pytest.mark.parametrize('change', ['rebound', 'unverified', 'disabled', 'scope', 'subject', 'snapshot', 'recipient'])
def test_monthly_outbox_and_retry_recheck_current_authority(delivery, change):
    db, admin, alice, process, sent = delivery
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    if change == 'rebound':
        alice.email = 'changed@test'
    elif change == 'unverified':
        alice.email_verified = False
    elif change == 'disabled':
        sub.enabled = False
    elif change == 'scope':
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
    elif change == 'subject':
        sub.subject_user_ids = ['bob']
    elif change == 'snapshot':
        note.snapshot_id = 'missing'
    elif change == 'recipient':
        note.recipient_user_id, note.recipient = admin.id, admin.email
    db.commit()
    process()
    assert not sent and note.status == 'needs_attention'
    with pytest.raises(AppError):
        extended.retry_notification(note.id, db, principal_for_user(alice))
    assert note.status == 'needs_attention'


def test_self_subscription_requires_full_team_scope_and_does_not_default_to_team_manager(delivery):
    db, admin, alice, process, sent = delivery
    alice.role = 'manager'
    db.scalar(select(TeamMember).filter_by(user_id='alice')).role = 'manager'
    db.add(Project(id='secret', name='保密项目'))
    db.flush()
    db.add(ProjectTeam(project_id='secret', team_id='team'))
    db.commit()
    actor = principal_for_user(alice)
    with pytest.raises(AppError) as error:
        add_subscription(dict(BODY, report_type='team'), db, actor)
    assert error.value.code == 'SNAPSHOT_SCOPE_INCOMPLETE'
    db.rollback()
    db.add(ProjectMember(project_id='secret', user_id='alice'))
    db.commit()
    sub = subscribe(db, alice, 'monthly', self_service=True, report_type='team')
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    assert note.recipient_user_id == alice.id and note.recipient != admin.email
    db.delete(db.scalar(select(ProjectMember).filter_by(project_id='secret', user_id='alice')))
    db.commit()
    process()
    assert not sent and note.status == 'needs_attention'
    assert not change_subscription(sub.id, {'enabled': False}, db, actor)['enabled']
    with pytest.raises(AppError):
        change_subscription(sub.id, {'enabled': True}, db, actor)


def test_self_retry_when_mail_sender_restored_never_delegates(ext_ctx, monkeypatch):
    db, admin, alice, _, factory, _ = ext_ctx
    actor = principal_for_user(alice)
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    assert note.status == 'needs_attention' and not note.attempts
    assert list_subscriptions(db, actor)[0]['deliveries'][0]['can_retry']
    sender(db)
    with pytest.raises(AppError) as error:
        extended.retry_notification(note.id, db, principal_for_user(admin))
    assert error.value.status == 404
    db.rollback()
    retry = extended.retry_notification(note.id, db, actor)
    assert 'body' not in retry and retry['recipient'] == alice.email and retry['status'] == 'pending'
    assert sub.status == 'active' and not sub.last_error
    assert not list_subscriptions(db, actor)[0]['deliveries'][0]['can_retry']
    attempts = []

    def uncertain(*args, **kwargs):
        attempts.append(args)
        raise AppError('MAIL_UNCERTAIN', '结果待复核', 503)

    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', uncertain)
    mail.process_outbox()
    db.expire_all()
    assert note.status == 'uncertain'
    with pytest.raises(AppError):
        extended.retry_notification(note.id, db, actor)
    db.rollback()
    deliver_period(db, sub, '2026-12-01')
    mail.process_outbox()
    assert len(attempts) == 1 and db.query(Notification).count() == 1


def test_monthly_scheduler_resumes_without_duplicating_or_sending_paused_month(delivery, monkeypatch):
    db, _, alice, process, sent = delivery

    class Clock(datetime):
        month_value = 12

        @classmethod
        def now(cls, tz=None):
            return cls(2026 if cls.month_value == 12 else 2027, cls.month_value, 15, 17, 30, tzinfo=extended.SHANGHAI)

    monkeypatch.setattr(extended, 'datetime', Clock)
    sub = subscribe(db, alice, 'monthly', self_service=True, month_day=15)
    actor = principal_for_user(alice)
    extended._process_subscriptions()
    process()
    assert sub.last_month == '2026-12-01' and len(sent) == 1
    change_subscription(sub.id, {'enabled': False}, db, actor)
    Clock.month_value = 2
    change_subscription(sub.id, {'enabled': True}, db, actor)
    extended._process_subscriptions()
    extended._process_subscriptions()
    process()
    assert sub.last_month == '2027-02-01' and len(sent) == 2
    assert sorted(db.scalars(select(ReportSnapshot.week_start))) == ['2026-12-01', '2027-02-01']


def test_self_concurrent_posts_return_one_subscription(ext_ctx):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    db, _, alice, _, factory, _ = ext_ctx
    actor = principal_for_user(alice)
    start = Barrier(2)

    def submit():
        with factory() as request:
            start.wait(timeout=5)
            return add_subscription(BODY, request, actor)['id']

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = [job.result(timeout=10) for job in [pool.submit(submit), pool.submit(submit)]]
    assert len(set(ids)) == db.query(ReportSubscription).count() == 1


def test_self_already_mailed_period_does_not_repeat_after_project_grant(delivery):
    db, _, alice, process, sent = delivery
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    process()
    db.add(Project(id='new', name='新授权项目'))
    db.flush()
    db.add_all([ProjectTeam(project_id='new', team_id='team'), ProjectMember(project_id='new', user_id=alice.id)])
    db.commit()
    deliver_period(db, sub, '2026-12-01')
    process()
    assert db.query(Notification).count() == len(sent) == 1


def test_old_blocked_report_does_not_silently_follow_a_new_address(ext_ctx):
    db, _, alice, _, _, _ = ext_ctx
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    original = note.recipient
    alice.email = 'new-mailbox@test'
    sender(db)
    deliver_period(db, sub, '2026-12-01')
    assert note.status == 'needs_attention' and note.recipient == original
    assert sub.status == 'blocked' and '地址' in sub.last_error
    assert not list_subscriptions(db, principal_for_user(alice))[0]['deliveries'][0]['can_retry']
    deliver_period(db, sub, '2027-01-01')
    following = db.scalar(select(Notification).where(Notification.id != note.id))
    assert following.status == 'pending' and following.recipient == alice.email


@pytest.mark.parametrize('base', ['', 'bad', 'https://user:pw@reports.example.test'])
def test_mail_links_never_guess_an_unconfigured_site(delivery, monkeypatch, base):
    db, _, alice, process, sent = delivery
    if not base:
        monkeypatch.delenv('TASK_CENTER_PUBLIC_URL')
    else:
        monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', base)
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    process()
    assert len(sent) == 1 and '报告中心' in sent[0][-1] and '://' not in sent[0][-1]


def test_self_subscription_interrupted_after_snapshot_commit_does_not_enqueue(delivery, monkeypatch):
    from task_center.integrations import stage_reporting
    db, _, alice, process, sent = delivery
    sub = subscribe(db, alice, 'monthly', self_service=True)
    original = stage_reporting.stage_report

    def pause(*args, **kwargs):
        report = original(*args, **kwargs)
        with database.SessionLocal() as request:
            change_subscription(sub.id, {'enabled': False}, request, principal_for_user(alice))
        return report

    monkeypatch.setattr(stage_reporting, 'stage_report', pause)
    deliver_period(db, sub, '2026-12-01')
    process()
    assert not sub.enabled and sub.status == 'disabled' and not sub.last_month
    assert not db.scalar(select(Notification)) and not sent


@pytest.mark.parametrize('cadence,period', [('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_word_link_opens_same_snapshot_only_while_authorized(api_ctx, monkeypatch, cadence, period):
    from io import BytesIO
    from docx import Document

    client, login, factory, _ = api_ctx
    login('alice')
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://devflow.example.test')
    with factory() as db:
        alice = db.get(User, 'alice')
        alice.email, alice.email_verified = 'alice@test', True
        sender(db)
        sub = subscribe(db, alice, cadence, self_service=True)
        deliver_period(db, sub, period)
        note = db.scalar(select(Notification))
        urls = [urlsplit(line) for line in note.body.splitlines() if line.startswith('https://')]
        assert '未完成工作与原因' in note.body
        assert parse_qs(urls[1].query)['snapshot_id'] == [note.snapshot_id]
    link = urls[1].path + '?' + urls[1].query
    result = client.get(link)
    assert result.status_code == 200 and result.headers['content-type'].endswith('wordprocessingml.document')
    doc = Document(BytesIO(result.content))
    assert any('未完成工作与原因' in p.text for p in doc.paragraphs)
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
        db.commit()
    assert client.get(link).status_code == 403
    login('bob')
    assert client.get(link).status_code == 403


@pytest.mark.parametrize('cadence,period', [('daily', '2026-12-11'), ('weekly', '2026-12-07')])
def test_historical_subscription_cannot_take_over_a_personal_queue(delivery, cadence, period):
    db, admin, alice, process, sent = delivery
    own = subscribe(db, alice, cadence, self_service=True)
    deliver_period(db, own, period)
    note = db.scalar(select(Notification))
    change_subscription(own.id, {'enabled': False}, db, principal_for_user(alice))
    historical = subscribe(db, admin, cadence, subject_user_ids=[alice.id])
    deliver_period(db, historical, period)
    process()
    assert not sent and note.subscription_id == own.id
    assert historical.status == 'blocked' and note.status == 'needs_attention'


@pytest.mark.parametrize('report_type', ['personal', 'team'])
@pytest.mark.parametrize('cadence,period', [('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_first_due_delivery_refreshes_early_manual_snapshot_and_then_freezes(delivery, report_type, cadence, period):
    from task_center.integrations.stage_reporting import stage_history, stage_report

    db, admin, alice, process, sent = delivery
    user = alice if report_type == 'personal' else admin
    actor = principal_for_user(user)
    task = db.get(Task, ext_draft(db, admin, title='月中核对稿')['id'])
    task.status, task.progress, task.start_date = 'in_progress', 10, '2026-12-07'
    db.commit()
    args = (db, actor, 'team', report_type, cadence)
    initial = stage_report(*args, date=period, generate=True)
    sub = subscribe(db, user, cadence, self_service=True, report_type=report_type)
    task.title, task.progress = '到点实际进展', 75
    db.commit()
    deliver_period(db, sub, period)
    note = db.scalar(select(Notification))
    assert note.snapshot_id != initial['snapshot_id']
    assert '到点实际进展' in note.body and '75%' in note.body
    assert {r['snapshot_id'] for r in stage_history(*args)} == {initial['snapshot_id'], note.snapshot_id}
    original = stage_report(*args, date=period, snapshot_id=initial['snapshot_id'])
    assert '月中核对稿' in str(original['stage']) and '到点实际进展' not in str(original['stage'])
    task.title, task.progress = '排队之后追加', 90
    db.commit()
    deliver_period(db, sub, period)
    process()
    deliver_period(db, sub, period)
    process()
    assert db.query(ReportSnapshot).count() == 2
    assert db.query(Notification).count() == len(sent) == 1
    assert '到点实际进展' in sent[0][-1] and '排队之后追加' not in sent[0][-1]


@pytest.mark.parametrize('cadence,period', [('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_concurrent_first_delivery_does_not_generate_or_enqueue_twice(delivery, cadence, period):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from task_center.integrations.stage_reporting import stage_report

    db, admin, alice, process, sent = delivery
    task = db.get(Task, ext_draft(db, admin, title='提前保存')['id'])
    task.status, task.start_date = 'in_progress', '2026-12-07'
    db.commit()
    stage_report(db, principal_for_user(alice), 'team', 'personal', cadence, date=period, generate=True)
    sub = subscribe(db, alice, cadence, self_service=True)
    task.title = '到点报告'
    db.commit()
    start = Barrier(2)

    def schedule():
        with database.SessionLocal() as worker:
            row = worker.get(ReportSubscription, sub.id)
            start.wait(timeout=5)
            deliver_period(worker, row, period)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(schedule), pool.submit(schedule)]
        for job in futures:
            job.result(timeout=10)
    process()
    assert db.query(ReportSnapshot).count() == 2
    assert db.query(Notification).count() == len(sent) == 1
    assert '到点报告' in sent[0][-1]


def test_historical_weekly_subscriber_keeps_the_original_snapshot(delivery):
    from task_center.integrations.stage_reporting import stage_report

    db, admin, alice, process, sent = delivery
    task = db.get(Task, ext_draft(db, admin, title='旧版固定内容')['id'])
    task.status, task.start_date = 'in_progress', '2026-12-07'
    db.commit()
    stage_report(db, principal_for_user(alice), 'team', 'personal', 'weekly', date='2026-12-07', generate=True)
    sub = subscribe(db, alice, 'weekly')
    task.title = '后来调整'
    db.commit()
    deliver_period(db, sub, '2026-12-07')
    process()
    assert db.query(ReportSnapshot).count() == len(sent) == 1
    assert '旧版固定内容' in sent[0][-1] and '后来调整' not in sent[0][-1]


@pytest.mark.parametrize('cadence,period', [('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_unchanged_team_snapshot_shared_and_separate_subscribers_have_private_addresses(delivery, cadence, period):
    from task_center.integrations.stage_reporting import stage_report

    db, admin, alice, process, sent = delivery
    alice.role = 'manager'
    db.scalar(select(TeamMember).filter_by(user_id=alice.id)).role = 'manager'
    task = db.get(Task, ext_draft(db, admin, title='同一份团队进展')['id'])
    task.status, task.start_date = 'in_progress', '2026-12-07'
    db.commit()
    report = stage_report(db, principal_for_user(admin), 'team', 'team', cadence, date=period, generate=True)
    for user in (admin, alice):
        sub = subscribe(db, user, cadence, self_service=True, report_type='team')
        deliver_period(db, sub, period)
    process()
    assert {item[0] for item in sent} == {admin.email, alice.email}
    assert db.query(Notification).count() == 2
    assert db.query(ReportSnapshot).count() == 1
    assert set(db.scalars(select(Notification.snapshot_id))) == {report['snapshot_id']}


@pytest.mark.parametrize('cadence,period', [('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
def test_uncertain_result_never_refreshes_or_resends_after_live_changes(delivery, cadence, period, monkeypatch):
    db, admin, alice, process, sent = delivery
    task = db.get(Task, ext_draft(db, admin, title='原始报告')['id'])
    task.status, task.start_date = 'in_progress', '2026-12-07'
    db.commit()
    sub = subscribe(db, alice, cadence, self_service=True)
    deliver_period(db, sub, period)

    def uncertain(*args, **kwargs):
        sent.append(args[-1])
        raise AppError('MAIL_UNCERTAIN', '结果未知，需人工核对', 503)

    monkeypatch.setattr(mail, 'send_message', uncertain)
    process()
    task.title = '收到未知结果后更新'
    db.commit()
    deliver_period(db, sub, period)
    process()
    assert len(sent) == db.query(Notification).count() == db.query(ReportSnapshot).count() == 1
    assert db.scalar(select(Notification)).status == 'uncertain'
    assert '原始报告' in sent[0] and '收到未知结果后更新' not in sent[0]


def test_missing_snapshot_after_unknown_result_cannot_be_treated_as_a_first_send(delivery):
    db, _, alice, process, sent = delivery
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    note.status = 'uncertain'
    db.delete(db.get(ReportSnapshot, note.snapshot_id))
    db.commit()
    with pytest.raises(AppError) as error:
        deliver_period(db, sub, '2026-12-01')
    assert error.value.code == 'MAIL_RECIPIENT_SCOPE_CHANGED'
    db.rollback()
    process()
    assert not sent and note.status == 'uncertain' and db.query(Notification).count() == 1


@pytest.mark.parametrize('change', ['cadence', 'time', 'team', 'resumed_on'])
def test_backfill_stops_as_soon_as_schedule_changes(ext_ctx, monkeypatch, change):
    from task_center.integrations import report_delivery

    db, admin, alice, _, factory, _ = ext_ctx
    sender(db)
    db.add(Team(id='other-team', name='另一团队', manager_id=admin.id))
    db.flush()
    db.add(TeamMember(team_id='other-team', user_id=alice.id))
    db.commit()
    sub = subscribe(db, alice, 'daily', self_service=True)
    actor = principal_for_user(alice)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 15, 18, 0, tzinfo=extended.SHANGHAI)

    monkeypatch.setattr(extended, 'datetime', Clock)
    calls = []

    def switch_after_first(worker, row, period):
        calls.append(period)
        deliver_period(worker, row, period)
        if len(calls) == 1:
            with factory() as request:
                if change == 'resumed_on':
                    change_subscription(sub.id, {'enabled': False}, request, actor)
                    change_subscription(sub.id, {'enabled': True}, request, actor)
                else:
                    body = {'cadence': {'cadence': 'monthly', 'month_day': 31}, 'time': {'time': '20:00'},
                            'team': {'team_id': 'other-team'}}[change]
                    change_subscription(sub.id, body, request, actor)

    monkeypatch.setattr(report_delivery, 'deliver_period', switch_after_first)
    extended._process_subscriptions()
    db.expire_all()
    assert calls == ['2026-12-11']
    assert sub.last_month is None
    assert [(s.cadence, s.week_start) for s in db.scalars(select(ReportSnapshot))] == [('daily', '2026-12-11')]
    extended._process_subscriptions()
    db.expire_all()
    # 改时刻后，15 日的新时间尚未到。切换团队或恢复则从 15 日开始。
    following = {'cadence': [], 'time': ['2026-12-14'], 'team': ['2026-12-15'], 'resumed_on': ['2026-12-15']}
    assert calls == ['2026-12-11', *following[change]]


def test_old_schedule_error_does_not_block_reconfigured_subscription(ext_ctx, monkeypatch):
    from task_center.integrations import report_delivery
    from test_daily_reports import set_clock

    db, _, alice, _, factory, _ = ext_ctx
    sender(db)
    set_clock(monkeypatch, 11)
    sub = subscribe(db, alice, 'daily', self_service=True)

    def outdated_error(worker, row, period):
        with factory() as request:
            change_subscription(sub.id, {'cadence': 'monthly'}, request, principal_for_user(alice))
        raise AppError('FORBIDDEN', '旧订阅失败', 403)

    monkeypatch.setattr(report_delivery, 'deliver_period', outdated_error)
    extended._process_subscriptions()
    db.expire_all()
    assert sub.cadence == 'monthly' and sub.status == 'active' and not sub.last_error


@pytest.mark.parametrize('was_sent', [False, True])
def test_abandoned_delivery_requires_explicit_manager_review_and_owner_retry(delivery, was_sent):
    db, admin, alice, process, sent = delivery
    actor = principal_for_user(alice)
    manager = principal_for_user(admin)
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))
    note.status, note.locked_until = 'sending', '2000-01-01T00:00:00+00:00'
    db.commit()
    process()
    assert note.status == 'uncertain' and not note.locked_until and not sent
    assert not list_subscriptions(db, actor)[0]['deliveries'][0]['can_retry']
    with pytest.raises(AppError):
        extended.retry_notification(note.id, db, actor)
    db.rollback()
    with pytest.raises(AppError):
        extended.resolve_notification(note.id, {'sent': False}, db, actor)
    db.rollback()
    for body in ({}, {'sent': 0}, {'sent': 'false'}):
        with pytest.raises(AppError):
            extended.resolve_notification(note.id, body, db, manager)
        db.rollback()
    # 历史版本在进程中断时已将状态置为 uncertain，但可能残留过期锁。
    note.locked_until = '2000-01-01T00:00:00+00:00'
    db.commit()
    extended.resolve_notification(note.id, {'sent': was_sent}, db, manager)
    assert not note.locked_until
    assert list_subscriptions(db, actor)[0]['deliveries'][0]['can_retry'] is (not was_sent)
    if was_sent:
        with pytest.raises(AppError):
            extended.retry_notification(note.id, db, actor)
        db.rollback()
        assert note.status == 'sent'
    else:
        with pytest.raises(AppError):
            extended.retry_notification(note.id, db, manager)
        db.rollback()
        assert extended.retry_notification(note.id, db, actor)['status'] == 'pending'
    process()
    assert len(sent) == (0 if was_sent else 1)


def test_outdated_notification_worker_cannot_override_manual_review(delivery, monkeypatch):
    db, admin, alice, process, _ = delivery
    sub = subscribe(db, alice, 'monthly', self_service=True)
    deliver_period(db, sub, '2026-12-01')
    note = db.scalar(select(Notification))

    def expired(*args, **kwargs):
        with database.SessionLocal() as recovery:
            row = recovery.get(Notification, note.id)
            row.locked_until = '2000-01-01T00:00:00+00:00'
            recovery.commit()
        mail.process_outbox()
        with database.SessionLocal() as reviewer:
            extended.resolve_notification(note.id, {'sent': True}, reviewer, principal_for_user(admin))
        raise AppError('MAIL_CONNECT_FAILED', '历史发件线程返回迟到结果', 503)

    monkeypatch.setattr(mail, 'send_message', expired)
    process()
    assert note.status == 'sent' and note.sent_at and not note.locked_until


def test_revoked_old_snapshot_does_not_block_later_authorized_months(ext_ctx, monkeypatch):
    db, _, alice, _, factory, _ = ext_ctx
    db.add(Project(id='removed', name='曾经的项目'))
    db.flush()
    db.add_all([ProjectTeam(project_id='removed', team_id='team'), ProjectMember(project_id='removed', user_id=alice.id)])
    db.commit()
    sub = subscribe(db, alice, 'monthly', month_day=15, self_service=True)

    class Clock(datetime):
        month = 12

        @classmethod
        def now(cls, tz=None):
            return cls(2026 if cls.month == 12 else 2027, cls.month, 15, 18, 0, tzinfo=extended.SHANGHAI)

    monkeypatch.setattr(extended, 'datetime', Clock)
    monkeypatch.setattr(database, 'SessionLocal', factory)
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda *args, **kwargs: sent.append(args[-1]))
    extended._process_subscriptions()
    db.expire_all()
    previous = db.scalar(select(Notification))
    assert previous.status == 'needs_attention' and sub.last_month == '2026-12-01'
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id=alice.id, project_id='removed')))
    sender(db)
    Clock.month = 3
    extended._process_subscriptions()
    mail.process_outbox()
    extended._process_subscriptions()
    mail.process_outbox()
    db.expire_all()
    assert sub.status == 'active' and sub.last_month == '2027-03-01'
    assert previous.status == 'needs_attention' and not previous.attempts and '授权' in previous.error
    assert len(sent) == 3 and all('2026-12-01' not in body for body in sent)
    assert db.query(ReportSnapshot).count() == db.query(Notification).count() == 4
    with pytest.raises(AppError) as denied:
        extended.retry_notification(previous.id, db, principal_for_user(alice))
    assert denied.value.code == 'MAIL_RECIPIENT_SCOPE_CHANGED'


@pytest.mark.parametrize('cadence,period', [('daily', '2026-12-11'), ('weekly', '2026-12-07'), ('monthly', '2026-12-01')])
@pytest.mark.parametrize('scope,locale', [('personal', 'zh-CN'), ('team', 'en-US')])
def test_report_outbox_attaches_editable_snapshot(ext_ctx, monkeypatch, cadence, period, scope, locale):
    from email import policy
    from email.parser import BytesParser
    from io import BytesIO
    from unittest.mock import Mock
    from docx import Document

    db, admin, alice, _, factory, _ = ext_ctx
    sender(db)
    user = alice if scope == 'personal' else admin
    user.locale = locale
    task = db.get(Task, ext_draft(db, admin, title='修复批量导出顺序 <b>表格</b>')['id'])
    task.created_at = '2026-12-10T01:00:00Z'
    task.status, task.progress, task.start_date = 'in_progress', 60, '2026-12-10'
    task.blocked_reason = '等待脱敏样表'
    db.commit()
    sub = subscribe(db, user, cadence, self_service=True, report_type=scope)
    deliver_period(db, sub, period)
    task.title = '快照以外的新内容'
    db.commit()

    smtp = Mock()
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'secret_value', lambda account: 'test-only')
    monkeypatch.setattr(mail.smtplib, 'SMTP', lambda *args, **kwargs: smtp)
    mail.process_outbox()
    smtp.send_message.assert_called_once()
    raw = smtp.send_message.call_args.args[0].as_bytes()
    message = BytesParser(policy=policy.default).parsebytes(raw)
    attachment, = message.iter_attachments()
    assert attachment.get_content_type() == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    assert attachment.get_filename() == f'{scope}-{cadence}-{period}.docx'
    document = Document(BytesIO(attachment.get_payload(decode=True)))
    assert document.paragraphs[0].style.name == 'Title'
    assert round(document.sections[0].page_width.cm) == 21
    assert 'PAGE' in document.sections[0].footer._element.xml
    text = '\n'.join(p.text for p in document.paragraphs)
    html = message.get_body(preferencelist=('html',)).get_content()
    assert '<h1' in html and '<h2' in html and '<li>' in html
    assert '<b>表格</b>' not in html and '&lt;b&gt;表格&lt;/b&gt;' in html
    for value in [text, html, message.get_body(preferencelist=('plain',)).get_content()]:
        assert '修复批量导出顺序' in value and '等待脱敏样表' in value
        assert '快照以外的新内容' not in value
    assert ('Completed' if locale == 'en-US' else '完成') in text
