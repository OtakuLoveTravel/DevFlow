"""当期报告自动保存、订阅状态和历史快照的隔离测试。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from test_api import api_ctx, make_task
from test_daily_reports import subscribe
from test_extended import ext_ctx
from test_self_report_subscriptions import delivery
from task_center.core.security import principal_for_user
from task_center.integrations.report_autosave import _subscription, autosave_report
from task_center.integrations.report_delivery import deliver_period
from task_center.integrations.records import Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.reporting import SHANGHAI
from task_center.models import ProjectTeam, Task, TeamMember, User


def current(cadence, scope='personal'):
    day = datetime.now(SHANGHAI).date()
    if cadence == 'weekly':
        day -= timedelta(days=day.weekday())
    elif cadence == 'monthly':
        day = day.replace(day=1)
    params = dict(team_id='team', report_type=scope, date=day.isoformat())
    if cadence == 'daily':
        return '/api/v1/reports/daily', params
    return '/api/v1/reports/stage', dict(params, cadence=cadence)


@pytest.mark.parametrize('cadence', ['daily', 'weekly', 'monthly'])
@pytest.mark.parametrize('scope,identity', [('personal', 'alice'), ('team', 'admin')])
def test_current_report_is_saved_once_then_versioned_and_never_sends_on_view(api_ctx, cadence, scope, identity):
    client, login, factory, _ = api_ctx
    login('admin')
    tid = make_task(client)['id']
    with factory() as db:
        task = db.get(Task, tid)
        task.status, task.progress = 'in_progress', 37
        db.commit()
    login(identity)
    path, params = current(cadence, scope)
    assert not client.get(path, params=params).json()['snapshot']
    first = client.post(path+'/autosave', json=params)
    assert first.status_code == 200, first.text
    report = first.json()
    assert report['snapshot'] and report['revision'] == 1
    assert report['subscription'] is None
    assert client.post(path+'/autosave', json=params).json() == report
    with factory() as db:
        db.get(Task, tid).progress = 68
        db.commit()
    second = client.post(path+'/autosave', json=params).json()
    assert second['revision'] == 2 and second['snapshot_id'] != report['snapshot_id']
    assert client.post(path+'/autosave', json=params).json() == second
    assert client.get(path, params=params).json()['snapshot_id'] == second['snapshot_id']
    old = client.get(path, params=dict(params, snapshot_id=report['snapshot_id'])).json()
    for row, progress in ((old, 37), (second, 68)):
        tasks = row['tasks'] if cadence == 'daily' else row['stage']['unfinished']
        assert next(t['progress'] for t in tasks if t['id'] == tid) == progress
    assert [r['revision'] for r in client.get(path+'/history', params=params).json()] == [2, 1]
    with factory() as db:
        assert db.query(ReportSnapshot).count() == 2
        saved = db.get(ReportSnapshot, second['snapshot_id'])
        assert saved.supersedes_id == report['snapshot_id']
        if cadence != 'daily':
            assert '自动保存' in saved.data['recalculation_reason']
        assert not db.scalar(select(ReportSubscription))
        assert not db.scalar(select(Notification).where(Notification.snapshot_id.is_not(None)))


@pytest.mark.parametrize('cadence', ['daily', 'weekly', 'monthly'])
def test_autosave_protects_subject_period_and_explicit_versions(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    login('admin')
    path, params = current(cadence)
    url = path+'/autosave'
    csrf = client.headers.pop('x-csrf-token')
    assert client.post(url, json=params).status_code == 403
    client.headers['x-csrf-token'] = csrf
    for extra in ({'snapshot_id': 'history'}, {'recipients': ['other@example.org']}, {'self_service': True}):
        assert client.post(url, json=dict(params, **extra)).status_code == 400
    assert client.post(url, json=dict(params, user_id='alice')).status_code == 403
    for day in ('2020-03-01', '2099-12-30'):
        assert client.post(url, json=dict(params, date=day)).json()['code'] == 'REPORT_PERIOD_CHANGED'
    login('alice')
    assert client.post(url, json=dict(params, report_type='team')).status_code == 403
    with factory() as db:
        assert not db.scalar(select(ReportSnapshot))


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_partial_team_only_sees_preview_and_other_manager_reuses_same_facts(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    login('admin')
    make_task(client)
    path, params = current(cadence, 'team')
    first = client.post(path+'/autosave', json=params).json()
    with factory() as db:
        db.get(User, 'alice').role = 'manager'
        db.scalar(select(TeamMember).filter_by(team_id='team', user_id='alice')).role = 'manager'
        db.commit()
    login('alice')
    second = client.post(path+'/autosave', json=params).json()
    assert second['snapshot_id'] == first['snapshot_id']
    with factory() as db:
        db.add(ProjectTeam(project_id='secret', team_id='team'))
        db.commit()
    preview = client.post(path+'/autosave', json=params).json()
    assert not preview['snapshot'] and not preview['can_generate'] and not preview['can_export']
    assert 'snapshot_id' not in preview and '保密项目' not in str(preview)
    with factory() as db:
        assert db.query(ReportSnapshot).count() == 1


def test_autosave_shows_only_the_current_owners_exact_schedule(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    path, params = current('weekly', 'team')
    with factory() as db:
        for owner, service, cadence in [('admin', True, 'monthly'), ('alice', True, 'weekly'), ('admin', False, 'weekly')]:
            db.add(ReportSubscription(team_id='team', report_type='team', cadence=cadence, owner_id=owner,
                                      self_service=service, time='00:15'))
        db.commit()
    assert client.post(path+'/autosave', json=params).json()['subscription'] is None
    with factory() as db:
        db.add(ReportSubscription(team_id='team', report_type='team', cadence='weekly', owner_id='admin',
                                  self_service=True, time='17:40', enabled=False, status='disabled'))
        db.commit()
    state = client.post(path+'/autosave', json=params).json()['subscription']
    assert state == dict(time='17:40', enabled=False, status='disabled', weekday=4, month_day=0)


@pytest.mark.parametrize('cadence', ['daily', 'weekly', 'monthly'])
def test_simultaneous_views_reuse_a_single_version(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    login('alice')
    path, params = current(cadence)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: client.post(path+'/autosave', json=params), range(3)))
    assert all(r.status_code == 200 for r in results)
    assert len({r.json()['snapshot_id'] for r in results}) == 1
    with factory() as db:
        assert db.query(ReportSnapshot).count() == 1


@pytest.mark.parametrize('cadence', ['daily', 'weekly', 'monthly'])
@pytest.mark.parametrize('scope', ['personal', 'team'])
def test_autosave_warns_after_email_rebinding_without_altering_schedule(delivery, cadence, scope):
    db, admin, alice, process, sent = delivery
    owner = admin if scope == 'team' else alice
    _, params = current(cadence, scope)
    sub = subscribe(db, owner, cadence, self_service=True, report_type=scope)
    deliver_period(db, sub, params['date'])
    note = db.scalar(select(Notification))
    original = (note.snapshot_id, note.recipient)
    schedule = (sub.status, sub.last_day, sub.last_week, sub.last_month)
    owner.email = 'changed@example.test'
    db.commit()
    process()
    assert not sent and note.status == 'needs_attention'
    report = autosave_report(db, principal_for_user(owner), params, daily=cadence == 'daily')
    assert report['subscription'] == dict(enabled=True, status='blocked', time='17:30', month_day=0, weekday=4)
    db.expire_all()
    assert (sub.status, sub.last_day, sub.last_week, sub.last_month) == schedule
    assert (note.snapshot_id, note.recipient) == original and db.query(Notification).count() == 1


@pytest.mark.parametrize('scope', ['personal', 'team'])
def test_only_exact_latest_self_delivery_affects_autosave_status(ext_ctx, scope):
    db, admin, alice, *_ = ext_ctx
    sub = subscribe(db, admin, 'weekly', self_service=True, report_type=scope)
    sub.last_week, sub.status, sub.last_error = '2026-12-07', 'active', ''
    snap = ReportSnapshot(id='saved', snapshot_key='saved', team_id='team', cadence='weekly',
                          subject_user_id=admin.id if scope == 'personal' else None,
                          week_start=sub.last_week, cutoff=sub.last_week, created_by=admin.id, data={})
    note = Notification(subscription_id=sub.id, team_id='team', snapshot_id=snap.id, recipient_user_id=admin.id,
                        recipient='old@example.test', dedupe_key='test', subject='private', body='private')
    db.add_all([snap, note])
    db.commit()

    def status():
        db.flush()
        return _subscription(db, admin.id, 'team', scope, 'weekly')['status']

    for state in ('pending', 'sending', 'retry', 'sent'):
        note.status = state
        assert status() == 'active'
    for state in ('preview', 'failed', 'uncertain', 'needs_attention'):
        note.status = state
        assert status() == 'blocked'
    for obj, key, value in (
        (note, 'recipient_user_id', alice.id), (note, 'subscription_id', 'another'),
        (note, 'team_id', 'other'), (snap, 'team_id', 'other'),
        (snap, 'subject_user_id', alice.id), (snap, 'cadence', 'daily'),
        (snap, 'week_start', '2026-11-30'), (sub, 'last_week', None),
    ):
        original = getattr(obj, key)
        setattr(obj, key, value)
        assert status() == 'active', key
        setattr(obj, key, original)
    sub.enabled, sub.status = False, 'disabled'
    assert status() == 'disabled'
