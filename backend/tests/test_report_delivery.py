"""同一报告只投递一次，切换团队或接替未尝试过的订阅时仍可送达。"""
import pytest
from sqlalchemy import select

from test_api import api_ctx
from test_daily_reports import sender, set_clock, subscribe
from test_extended import ext_ctx
from task_center import extended
from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import mail
from task_center.integrations.records import MailAccount, Notification, ReportSnapshot
from task_center.models import Team, TeamMember
from task_center.report_subscriptions import change_subscription, list_subscriptions


@pytest.fixture
def deliveries(ext_ctx, monkeypatch):
    db, admin, alice, _, factory, _ = ext_ctx
    set_clock(monkeypatch, 11)
    sent = []
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', lambda account, recipient, subject, body, **kwargs: sent.append(body))

    def run():
        extended._process_subscriptions()
        mail.process_outbox()
        db.expire_all()

    return db, alice, principal_for_user(alice), run, sent


def test_switching_personal_weekly_team_in_same_week_delivers_both_scopes(deliveries, monkeypatch):
    db, alice, actor, run, sent = deliveries
    sender(db)
    set_clock(monkeypatch, 14)
    account = db.scalar(select(MailAccount))
    account.team_ids = ['team', 'another']
    db.add(Team(id='another', name='另一团队', manager_id='admin', default_mail_account_id=account.id))
    db.flush()
    db.add(TeamMember(team_id='another', user_id=alice.id))
    sub = subscribe(db, alice, cadence='weekly', weekday=0)
    sub.created_at = '2026-12-14T00:00:00+00:00'
    db.commit()
    run()
    original = db.scalar(select(Notification))
    assert original.status == 'sent' and len(sent) == 1
    # 已有环境的旧键必须在切回同一快照时继续生效。
    original.dedupe_key = f'personal:{sub.id}:{alice.id}:2026-12-14'
    db.commit()
    change_subscription(sub.id, {'team_id':'another'}, db, actor)
    run()
    assert len(sent) == 2
    rows = list_subscriptions(db, actor)[0]['deliveries']
    assert len(rows) == 1 and rows[0]['status'] == 'sent' and rows[0]['id'] != original.id
    change_subscription(sub.id, {'team_id':'team'}, db, actor)
    run()
    assert len(sent) == 2
    assert db.query(ReportSnapshot).count() == db.query(Notification).count() == 2
    assert list_subscriptions(db, actor)[0]['deliveries'][0]['id'] == original.id


@pytest.mark.parametrize('cadence', ['daily', 'weekly'])
def test_duplicate_recovers_after_first_subscription_paused_and_sender_repaired(deliveries, cadence):
    db, alice, actor, run, sent = deliveries
    first = subscribe(db, alice, cadence)
    second = subscribe(db, alice, cadence)
    run()
    note = db.scalar(select(Notification))
    assert note.status == 'needs_attention' and note.attempts == 0
    assert first.status == second.status == 'blocked'
    current, alternate = (first, second) if note.subscription_id == first.id else (second, first)
    change_subscription(current.id, {'enabled':False}, db, actor)
    sender(db)
    run()
    run()
    assert len(sent) == 1
    assert db.query(Notification).count() == 1
    assert note.subscription_id == alternate.id and note.status == 'sent'
    assert alternate.status == 'active' and current.status == 'disabled'
    assert next(row for row in list_subscriptions(db, actor) if row['id']==alternate.id)['deliveries'][0]['status'] == 'sent'


@pytest.mark.parametrize('uncertain', [False, True])
def test_duplicate_cannot_requeue_sent_or_uncertain_after_original_is_paused(deliveries, monkeypatch, uncertain):
    db, alice, actor, run, sent = deliveries
    sender(db)
    first = subscribe(db, alice)
    if uncertain:
        def unknown(*args, **kwargs):
            sent.append(args[-1])
            raise AppError('MAIL_UNCERTAIN', '结果待核对', 503)
        monkeypatch.setattr(mail, 'send_message', unknown)
    run()
    change_subscription(first.id, {'enabled':False}, db, actor)
    subscribe(db, alice)
    run()
    run()
    note = db.scalar(select(Notification))
    assert db.query(Notification).count() == len(sent) == 1
    assert note.status == ('uncertain' if uncertain else 'sent') and note.subscription_id == first.id


def test_personal_weekly_history_follows_captured_scope_after_project_changes(api_ctx):
    from task_center.models import ProjectMember, ProjectTeam
    client, login, factory, _ = api_ctx
    login('alice')
    params = {'team_id':'team', 'week_start':'2026-12-07'}
    path = '/api/v1/reports/personal'
    original = client.post(path + '/generate', json=params).json()
    snapshot_id = original['snapshot_id']
    with factory() as db:
        db.add(ProjectTeam(team_id='team', project_id='secret'))
        db.add(ProjectMember(user_id='alice', project_id='secret'))
        db.commit()
    history = client.get(path + '/history', params={'team_id':'team'}).json()
    assert [item['snapshot_id'] for item in history] == [snapshot_id]
    query = dict(params, snapshot_id=snapshot_id, week_start='2026-12-11')
    viewed = client.get(path, params=query)
    assert viewed.status_code == 200 and viewed.json() == original
    assert client.get(path, params=dict(query, week_start='2026-12-14')).status_code == 404
    daily = client.post('/api/v1/reports/daily/generate', json={'team_id':'team','date':'2026-12-07'}).json()
    assert client.get(path, params=dict(query, snapshot_id=daily['snapshot_id'])).status_code == 404
    with factory() as db:
        db.query(ProjectMember).filter_by(user_id='alice', project_id='project').delete()
        db.commit()
    assert client.get(path, params=query).status_code == 403
    assert client.get(path + '/history', params={'team_id':'team'}).json() == []


@pytest.mark.parametrize('cadence', ['daily', 'weekly'])
def test_managed_delivery_summary_excludes_previous_personal_recipient(deliveries, cadence):
    from task_center.models import Project, ProjectMember, ProjectTeam, User
    db, alice, _, run, sent = deliveries
    sender(db)
    sam = User(id='sam', name='乙项目负责人', email='sam@test', password_hash='x', role='member')
    db.add_all([sam, Project(id='other', name='乙项目')])
    db.flush()
    db.add_all([ProjectTeam(project_id='other', team_id='team'),
                ProjectMember(project_id='other', user_id='sam', role='manager'),
                ProjectMember(project_id='other', user_id='bob')])
    db.get(User, 'bob').email_verified = True
    admin = db.get(User, 'admin')
    sub = subscribe(db, admin, cadence, subject_user_ids=[alice.id])
    run()
    assert len(sent) == 1
    assert list_subscriptions(db, principal_for_user(sam)) == []
    original = db.scalar(select(Notification))
    change_subscription(sub.id, {'subject_user_ids':['bob']}, db, principal_for_user(admin))
    run()
    assert len(sent) == 2
    rows = list_subscriptions(db, principal_for_user(sam))
    assert len(rows) == 1
    assert [item['recipient_user_id'] for item in rows[0]['deliveries']] == ['bob']
    assert original.id not in str(rows) and alice.email not in str(rows)


def test_team_delivery_summary_excludes_old_personal_reports_and_removed_addresses(deliveries):
    from task_center.models import User
    db, alice, _, run, sent = deliveries
    sender(db)
    admin = db.get(User, 'admin')
    actor = principal_for_user(admin)
    sub = subscribe(db, admin, subject_user_ids=['admin'])
    run()
    change_subscription(sub.id, {'report_type':'team', 'recipients':['admin@test']}, db, actor)
    run()
    assert len(sent) == 2
    assert len(list_subscriptions(db, actor)[0]['deliveries']) == 1
    alice.role = 'manager'
    db.scalar(select(TeamMember).filter_by(team_id='team', user_id=alice.id)).role = 'manager'
    db.commit()
    change_subscription(sub.id, {'recipients':[alice.email]}, db, actor)
    run()
    rows = list_subscriptions(db, actor)[0]['deliveries']
    assert len(sent) == 3 and [item['recipient_user_id'] for item in rows] == ['alice']
    assert alice.email not in str(rows)


@pytest.mark.parametrize('cadence', ['daily', 'weekly'])
@pytest.mark.parametrize('same_round', [False, True])
def test_new_subscription_takes_unsent_queue_from_paused_owner(deliveries, cadence, same_round):
    db, alice, actor, run, sent = deliveries
    sender(db)
    first = subscribe(db, alice, cadence)
    if same_round:
        second = subscribe(db, alice, cadence)
    extended._process_subscriptions()
    db.expire_all()
    note = db.scalar(select(Notification))
    assert note.subscription_id == first.id and note.status == 'pending' and note.attempts == 0
    original_id = note.id
    change_subscription(first.id, {'enabled':False}, db, actor)
    if same_round:
        # 两条订阅都见过该期的 pending。先处理原通知，再次调度时才有机会接替。
        mail.process_outbox()
        db.expire_all()
        assert not sent and note.status == 'needs_attention' and note.attempts == 0
    else:
        second = subscribe(db, alice, cadence)
    run()
    run()
    assert len(sent) == 1
    assert db.query(Notification).count() == 1
    assert note.id == original_id and note.subscription_id == second.id
    assert note.status == 'sent' and note.attempts == 1
    assert first.status == 'disabled' and second.status == 'active'


def test_active_pending_owner_is_not_replaced_and_duplicate_rechecks_after_delivery(deliveries):
    db, alice, actor, run, sent = deliveries
    sender(db)
    first = subscribe(db, alice)
    second = subscribe(db, alice)
    extended._process_subscriptions()
    db.expire_all()
    note = db.scalar(select(Notification))
    assert note.subscription_id == first.id and note.status == 'pending'
    assert second.status == 'blocked' and second.last_error
    mail.process_outbox()
    run()
    assert note.subscription_id == first.id and note.status == 'sent' and len(sent) == 1
    assert second.status == 'active' and not second.last_error


@pytest.mark.parametrize('state,attempts', [('pending',1), ('sending',0), ('needs_attention',1), ('uncertain',0), ('sent',1)])
def test_duplicate_does_not_steal_locked_or_attempted_delivery(deliveries, state, attempts):
    db, alice, actor, _, sent = deliveries
    sender(db)
    first = subscribe(db, alice)
    extended._process_subscriptions()
    note = db.scalar(select(Notification))
    note.status = state
    note.attempts = attempts
    db.commit()
    change_subscription(first.id, {'enabled':False}, db, actor)
    subscribe(db, alice)
    extended._process_subscriptions()
    db.expire_all()
    assert note.subscription_id == first.id and note.status == state and note.attempts == attempts
    assert db.query(Notification).count() == 1 and not sent


def test_inflight_sender_wins_when_scheduler_saw_a_stale_pending_record(deliveries):
    from task_center.integrations.report_delivery import deliver_period

    db, alice, actor, _, sent = deliveries
    sender(db)
    first = subscribe(db, alice)
    extended._process_subscriptions()
    note = db.scalar(select(Notification))
    change_subscription(first.id, {'enabled':False}, db, actor)
    second = subscribe(db, alice)
    # 在调度事务已有 pending 实例时，另一个会话完成发件领取。
    with database.SessionLocal() as worker:
        claimed = worker.get(Notification, note.id)
        claimed.status = 'sending'
        claimed.locked_until = '2099-12-11T00:00:00+00:00'
        worker.commit()
    assert note.status == 'pending'
    deliver_period(db, second, '2026-12-11')
    db.expire_all()
    assert note.subscription_id == first.id and note.status == 'sending' and note.locked_until
    assert second.status == 'blocked' and not sent


def test_post_smtp_errors_never_reopen_transfer_even_with_same_error_code(deliveries, monkeypatch):
    db, alice, actor, run, sent = deliveries
    sender(db)
    first = subscribe(db, alice)

    def attempted(*args, **kwargs):
        sent.append(args[-1])
        raise AppError('MAIL_RECIPIENT_SCOPE_CHANGED', '模拟 SMTP 已开始后的异常', 503)

    monkeypatch.setattr(mail, 'send_message', attempted)
    run()
    change_subscription(first.id, {'enabled':False}, db, actor)
    subscribe(db, alice)
    run()
    note = db.scalar(select(Notification))
    assert note.subscription_id == first.id and note.attempts == 1 and len(sent) == 1
