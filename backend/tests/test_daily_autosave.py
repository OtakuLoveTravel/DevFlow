"""自动保存可创建新版，已有通知始终引用投递时的授权版本。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import select

from test_daily_reports import sender, subscribe
from test_extended import ext_ctx, ext_draft
from test_self_report_subscriptions import delivery
from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations.daily_reporting import DailyScope
from task_center.integrations.records import Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.report_delivery import REPORT_SNAPSHOT_LOCK, deliver_period
from task_center.integrations.stage_reporting import stage_report
from task_center.models import Project, ProjectMember, ProjectTeam, Task, TeamMember, User
from task_center.services import TaskService

DAY = '2026-12-11'
WEEK = '2026-12-07'


def work(db, admin):
    task = db.get(Task, ext_draft(db, admin, title='上午记录')['id'])
    task.created_at, task.start_date = '2026-12-11T01:00:00Z', DAY
    task.status, task.progress = 'in_progress', 25
    db.commit()
    return task


def save(db, user, kind='personal', cadence='daily'):
    actor = principal_for_user(user)
    with REPORT_SNAPSHOT_LOCK:
        TaskService(db, actor).write_lock()
        if cadence == 'daily':
            result = DailyScope(db, actor, 'team', kind, None).report(DAY, generate=True, refresh=True)
        else:
            result = stage_report(db, actor, 'team', kind, cadence, date=WEEK, generate=True, refresh=True)
        db.commit()
        return result


@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_daily_refresh_reuses_unchanged_facts_and_orders_immutable_versions(ext_ctx, kind):
    db, admin, alice, *_ = ext_ctx
    user = alice if kind == 'personal' else admin
    actor = principal_for_user(user)
    task = work(db, admin)
    scope = DailyScope(db, actor, 'team', kind, None)
    assert not scope.report(DAY)['snapshot']
    original = scope.report(DAY, generate=True)
    db.commit()
    assert original == save(db, user, kind)
    task.progress = 65
    db.commit()
    current = save(db, user, kind)
    assert current['revision'] == 2 and current['supersedes_id'] == original['snapshot_id']
    assert current['tasks'][0]['progress'] == 65
    assert current == save(db, user, kind)
    task.progress = 85
    db.commit()
    scope = DailyScope(db, actor, 'team', kind, None)
    assert scope.report(DAY) == scope.report(DAY, generate=True) == current
    assert scope.report(DAY, original['snapshot_id']) == original
    assert original['tasks'][0]['progress'] == 25
    db.query(ReportSnapshot).update({'created_at': '2026-12-11T02:00:00Z'})
    db.commit()
    assert [r['snapshot_id'] for r in scope.history()] == [current['snapshot_id'], original['snapshot_id']]
    assert not db.scalar(select(Notification))
    for params in ({}, {'snapshot_id': original['snapshot_id'], 'generate': True}):
        with pytest.raises(AppError) as error:
            scope.report(DAY, refresh=True, **params)
        assert error.value.code == 'VALIDATION_ERROR'


@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_first_daily_delivery_refreshes_then_pins_snapshot_across_later_saves(delivery, kind):
    db, admin, alice, process, sent = delivery
    user = alice if kind == 'personal' else admin
    task = work(db, admin)
    early = save(db, user, kind)
    sub = subscribe(db, user, self_service=True, report_type=kind)
    task.progress = 70
    db.commit()
    deliver_period(db, sub, DAY)
    note = db.scalar(select(Notification))
    frozen = db.get(ReportSnapshot, note.snapshot_id)
    assert frozen.supersedes_id == early['snapshot_id'] and frozen.data['tasks'][0]['progress'] == 70
    task.progress = 95
    db.commit()
    latest = save(db, user, kind)
    assert latest['supersedes_id'] == frozen.id
    task.progress = 99
    db.commit()
    for _ in range(2):
        deliver_period(db, sub, DAY)
        process()
    assert db.query(ReportSnapshot).count() == 3
    assert db.query(Notification).count() == len(sent) == 1
    assert note.status == 'sent' and note.snapshot_id == frozen.id
    assert f'snapshot_id={frozen.id}' in sent[0][-1]


@pytest.mark.parametrize('kind', ['personal', 'team'])
@pytest.mark.parametrize('cadence,period', [('daily', DAY), ('weekly', WEEK)])
@pytest.mark.parametrize('status', ['sent', 'uncertain', 'needs_attention'])
def test_legacy_subscriber_never_queues_another_revision(delivery, kind, cadence, period, status):
    db, admin, alice, process, sent = delivery
    task = work(db, admin)
    user = alice if kind == 'personal' else admin
    target = {'subject_user_ids': [user.id]} if kind == 'personal' else {'recipients': [user.email]}
    sub = subscribe(db, admin, cadence, report_type=kind, **target)
    deliver_period(db, sub, period)
    note = db.scalar(select(Notification))
    original_id = note.snapshot_id
    note.status = status
    note.attempts = int(status != 'needs_attention')
    task.progress = 90
    db.commit()
    assert save(db, user, kind, cadence)['snapshot_id'] != original_id
    deliver_period(db, sub, period)
    process()
    assert db.query(Notification).count() == 1 and note.snapshot_id == original_id
    if status == 'needs_attention':
        assert len(sent) == 1 and note.status == 'sent' and f'snapshot_id={original_id}' in sent[0][-1]
    else:
        assert not sent and note.status == status


def test_removed_project_blocks_links_and_queued_version_even_after_autosave(delivery):
    db, admin, alice, process, sent = delivery
    work(db, admin)
    sub = subscribe(db, alice, self_service=True)
    deliver_period(db, sub, DAY)
    note = db.scalar(select(Notification))
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id=alice.id)))
    db.commit()
    current = save(db, alice)
    assert current['tasks'] == [] and current['snapshot_id'] != note.snapshot_id
    scope = DailyScope(db, principal_for_user(alice), 'team', 'personal', None)
    assert [r['snapshot_id'] for r in scope.history()] == [current['snapshot_id']]
    with pytest.raises(AppError, match='授权范围'):
        scope.report(DAY, snapshot_id=note.snapshot_id)
    with pytest.raises(AppError, match='授权范围'):
        deliver_period(db, sub, DAY)
    db.rollback()
    process()
    assert not sent and note.status == 'needs_attention' and db.query(Notification).count() == 1


def test_concurrent_daily_save_and_schedulers_share_one_snapshot_and_queue(delivery):
    db, admin, alice, process, sent = delivery
    task = work(db, admin)
    save(db, alice)
    sub = subscribe(db, alice, self_service=True)
    task.progress = 80
    db.commit()
    start = Barrier(3)

    def run(autosave):
        with database.SessionLocal() as worker:
            subscription = worker.get(ReportSubscription, sub.id)
            start.wait(timeout=5)
            if autosave:
                save(worker, alice)
            else:
                deliver_period(worker, subscription, DAY)

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(run, flag) for flag in (True, False, False)]
        for job in jobs:
            job.result(timeout=10)
    process()
    assert len(sent) == db.query(Notification).count() == 1
    assert db.query(ReportSnapshot).count() == 2
    queued = db.get(ReportSnapshot, db.scalar(select(Notification.snapshot_id)))
    assert queued.revision == 2 and queued.data['tasks'][0]['progress'] == 80


def test_failed_enqueue_rolls_back_the_daily_revision(delivery, monkeypatch):
    from task_center.integrations import report_delivery

    db, admin, alice, _, sent = delivery
    task = work(db, admin)
    original = save(db, alice)
    sub = subscribe(db, alice, self_service=True)
    task.progress = 80
    db.commit()

    def fail(*args):
        raise AppError('TEST_FAILURE', '模拟入队失败')

    monkeypatch.setattr(report_delivery, '_queue', fail)
    with pytest.raises(AppError, match='模拟入队失败'):
        deliver_period(db, sub, DAY)
    db.rollback()
    assert list(db.scalars(select(ReportSnapshot.id))) == [original['snapshot_id']]
    assert not db.scalar(select(Notification)) and not sub.last_day and not sent


@pytest.mark.parametrize('cadence,period', [('daily', DAY), ('weekly', WEEK)])
def test_each_legacy_team_recipient_retains_their_first_version(delivery, cadence, period):
    db, admin, alice, process, sent = delivery
    alice.role = 'manager'
    db.scalar(select(TeamMember).filter_by(user_id=alice.id)).role = 'manager'
    task = work(db, admin)
    sub = subscribe(db, admin, cadence, report_type='team', recipients=[admin.email])
    deliver_period(db, sub, period)
    first = db.scalar(select(Notification))
    first.status = 'needs_attention'
    sub.recipients = [admin.email, alice.email]
    task.progress = 90
    db.commit()
    second = save(db, admin, 'team', cadence)
    assert second['snapshot_id'] != first.snapshot_id
    for _ in range(2):
        deliver_period(db, sub, period)
        process()
    assert len(sent) == db.query(Notification).count() == 2
    bodies = {email: body for email, _, body in sent}
    assert f'snapshot_id={first.snapshot_id}' in bodies[admin.email]
    assert f"snapshot_id={second['snapshot_id']}" in bodies[alice.email]


def test_legacy_team_retry_checks_its_own_snapshot_even_if_latest_has_lost_access(delivery):
    db, admin, _, process, sent = delivery
    work(db, admin)
    sub = subscribe(db, admin, report_type='team', recipients=[admin.email])
    deliver_period(db, sub, DAY)
    first = db.scalar(select(Notification))
    first.status = 'needs_attention'
    db.add(Project(id='other', name='临时项目'))
    link = ProjectTeam(project_id='other', team_id='team')
    db.add(link)
    db.commit()
    latest = save(db, admin, 'team')
    db.delete(link)
    db.commit()
    scope = DailyScope(db, principal_for_user(admin), 'team', 'team', None)
    with pytest.raises(AppError, match='授权范围'):
        scope.report(DAY, snapshot_id=latest['snapshot_id'])
    deliver_period(db, sub, DAY)
    process()
    assert len(sent) == db.query(Notification).count() == 1
    assert f'snapshot_id={first.snapshot_id}' in sent[0][-1]


@pytest.mark.parametrize('self_first', [True, False])
@pytest.mark.parametrize('kind', ['personal', 'team'])
@pytest.mark.parametrize('cadence,period', [('daily', DAY), ('weekly', WEEK)])
def test_legacy_and_self_subscriptions_share_one_delivery_after_new_save(
        delivery, self_first, kind, cadence, period):
    db, admin, alice, process, sent = delivery
    task = work(db, admin)
    user = alice if kind == 'personal' else admin
    target = {'subject_user_ids': [user.id]} if kind == 'personal' else {'recipients': [user.email]}
    own = subscribe(db, user, cadence, self_service=True, report_type=kind)
    legacy = subscribe(db, admin, cadence, report_type=kind, **target)
    first, second = (own, legacy) if self_first else (legacy, own)
    deliver_period(db, first, period)
    note = db.scalar(select(Notification))
    original_id = note.snapshot_id
    task.progress = 90
    db.commit()
    assert save(db, user, kind, cadence)['snapshot_id'] != original_id
    for _ in range(2):
        deliver_period(db, second, period)
        process()
    assert db.query(ReportSnapshot).count() == 2
    assert len(sent) == db.query(Notification).count() == 1
    assert note.subscription_id == first.id and note.snapshot_id == original_id
    assert sent[0][0] == user.email and f'snapshot_id={original_id}' in sent[0][-1]


@pytest.mark.parametrize('cadence,period', [('daily', DAY), ('weekly', WEEK)])
def test_legacy_pending_report_does_not_follow_rebound_address_after_another_save(ext_ctx, cadence, period):
    db, admin, alice, *_ = ext_ctx
    task = work(db, admin)
    sub = subscribe(db, admin, cadence, subject_user_ids=[alice.id])
    deliver_period(db, sub, period)
    note = db.scalar(select(Notification))
    original = (note.snapshot_id, note.recipient)
    assert note.status == 'needs_attention'
    task.progress, alice.email = 90, 'changed@example.test'
    db.commit()
    assert save(db, alice, 'personal', cadence)['snapshot_id'] != original[0]
    sender(db)
    deliver_period(db, sub, period)
    assert db.query(Notification).count() == 1
    assert (note.snapshot_id, note.recipient) == original
    assert note.status == 'needs_attention' and sub.status == 'blocked'


@pytest.mark.parametrize('cadence,period', [('daily', DAY), ('weekly', WEEK)])
def test_one_revoked_personal_version_never_blocks_other_legacy_recipients(delivery, cadence, period):
    db, admin, alice, process, sent = delivery
    work(db, admin)
    sub = subscribe(db, admin, cadence, subject_user_ids=[alice.id])
    deliver_period(db, sub, period)
    note = db.scalar(select(Notification))
    note.status = 'needs_attention'
    bob = db.get(User, 'bob')
    bob.email_verified = True
    sub.subject_user_ids = [alice.id, bob.id]
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id=alice.id)))
    db.commit()
    assert save(db, alice, 'personal', cadence)['snapshot_id'] != note.snapshot_id
    deliver_period(db, sub, period)
    process()
    assert note.status == 'needs_attention' and sub.status == 'blocked'
    assert [item[0] for item in sent] == [bob.email]
