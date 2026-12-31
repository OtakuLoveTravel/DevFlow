"""G13 只捕获本地出箱决策。队列和人工重试都须重验本轮的可办性。"""
import pytest
from sqlalchemy import select

from task_center import offboarding
from task_center.api import patch_project, patch_user
from task_center.inbox import get_notifications, mark
from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.extended import retry_notification
from task_center.integrations import mail
from task_center.integrations.records import Notification
from task_center.services import TaskService
from test_rule_f11 import retain
from test_task_dispatch import routed, ext_ctx, ext_draft, act

TITLE = '下游专项审单'


def setup(routed,monkeypatch,strict=False):
    db, mgr, admin, _, _ = routed
    admin.email_verified = True
    db.commit()
    parent = act(mgr,ext_draft(db,admin,title='前置'),'publish')
    parent = act(mgr,act(mgr,act(mgr,parent,'start'),'submit',summary='来源'),'accept')
    child = mgr.create_task(dict(title=TITLE,type='ticket',project_id='project',owner_team_id='team',
        assignee_id='alice',acceptor_id='admin',dependency_ids=[parent['id']],
        strict_dependency_ids=[parent['id']] if strict else []))
    sent = act(mgr,act(mgr,act(mgr,child,'publish'),'start'),'submit',summary='下游材料')
    note = db.scalar(select(Notification).where(Notification.dedupe_key.startswith(
        f"task:{sent['id']}:submit:")))
    assert note.status == 'pending'
    calls = []

    def capture(account, recipient, subject, body, **options):
        if TITLE in subject + body and '决定通过或退回' in body:
            calls.append(recipient)

    monkeypatch.setattr(mail,'send_message',capture)
    return parent, sent, note, calls


def reopen(mgr, parent):
    delivery = mgr.list_deliveries(parent['id'])[0]
    return act(mgr,parent,'return_accepted',delivery_id=delivery['id'],reason='重新核对')


def restore(mgr, parent):
    return act(mgr,act(mgr,parent,'submit',summary='修订'),'accept')


def twice(db):
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()


@pytest.mark.parametrize('case',['normal','ordinary','strict','downgrade','pause','restored','keep','overlap'])
def test_original_recipient_only_once_when_actionable(routed,monkeypatch,case):
    db, mgr, admin, _, _ = routed
    parent, task, note, calls = setup(routed,monkeypatch,case=='strict')
    actor = principal_for_user(admin)
    if case in ('ordinary','strict','restored','overlap'):
        parent = reopen(mgr,parent)
    if case == 'restored':
        restore(mgr,parent)
    if case in ('downgrade','keep','overlap'):
        patch_user('alice',dict(role='viewer'),actor,db)
    if case == 'pause':
        patch_project('project',dict(status='paused'),actor,db)
    twice(db)
    if case not in ('normal','restored'):
        assert calls == [] and note.status == 'preview' and note.attempts == 0
        for _ in range(2):
            with pytest.raises(AppError) as denied:
                retry_notification(note.id,db,actor)
            assert denied.value.code == 'MAIL_TASK_STALE'
            db.rollback()
        assert note.status == 'preview'
        if case == 'pause':
            patch_project('project',dict(status='active'),actor,db)
        if case in ('downgrade','overlap'):
            patch_user('alice',dict(role='member'),actor,db)
        if case == 'keep':
            row = mgr.get_task(task['id'])
            mgr.retain_delivery(row['id'],dict(expected_version=row['version'],**retain(row)))
        if case == 'overlap':
            twice(db)
            assert not calls and note.status=='preview'
        if case in ('ordinary','strict','overlap'):
            restore(mgr,parent)
        twice(db)
    if case == 'strict':
        assert not calls and note.status == 'preview' and note.attempts == 0
        assert mgr.get_task(task['id'])['needs_coordination']
    else:
        assert calls == [admin.email] and note.status=='sent' and note.attempts==1
        twice(db)
        assert calls == [admin.email]
    assert len(list(db.scalars(select(Notification).where(
        Notification.dedupe_key.startswith(f"task:{task['id']}:submit:"))))) == 1


def test_superseded_delivery_never_requeued(routed,monkeypatch):
    db, mgr, admin, _, _ = routed
    parent, task, note, calls = setup(routed,monkeypatch)
    parent = reopen(mgr,parent)
    twice(db)
    assert calls == []
    returned = act(mgr,task,'reject',reason='换版')
    restore(mgr,parent)
    act(mgr,returned,'submit',summary='更正后的交付')
    twice(db)
    assert calls == [admin.email] and note.status == 'preview'
    with pytest.raises(AppError) as denied:
        retry_notification(note.id,db,principal_for_user(admin))
    assert denied.value.code == 'MAIL_TASK_STALE'


def test_recovery_during_outbox_preflight_is_not_lost(routed,monkeypatch):
    db, mgr, admin, _, _ = routed
    parent, task, note, calls = setup(routed,monkeypatch)
    parent = reopen(mgr,parent)
    check = mail.check_recipient_scope
    pending = [True]

    def interleave(worker,row,user,**options):
        try:
            return check(worker,row,user,**options)
        except AppError:
            if pending and row.id==note.id:
                pending.pop()
                with database.SessionLocal() as request:
                    restore(TaskService(request,principal_for_user(admin)),parent)
            raise

    monkeypatch.setattr(mail,'check_recipient_scope',interleave)
    twice(db)
    assert not pending and calls==[admin.email] and note.attempts == 1 and note.status=='sent'


@pytest.mark.parametrize('status',['sent','uncertain','failed'])
def test_recovery_does_not_reopen_attempted_delivery(routed,monkeypatch,status):
    db, mgr, admin, _, _ = routed
    parent, task, note, calls = setup(routed,monkeypatch)
    note.status, note.attempts = status, 1
    db.commit()
    parent = reopen(mgr,parent)
    with pytest.raises(AppError):
        retry_notification(note.id,db,principal_for_user(admin))
    db.rollback()
    restore(mgr,parent)
    twice(db)
    assert not calls and note.status==status and note.attempts==1


@pytest.mark.parametrize('prior', ['normal', 'read', 'later'])
@pytest.mark.parametrize('channel', ['mail', 'inbox'])
def test_transfer_existing_delivery(routed, monkeypatch, channel, prior):
    db, mgr, admin, _, _ = routed
    _, task, note, calls = setup(routed, monkeypatch)
    actor = principal_for_user(admin)
    key = task['id']

    def notice():
        row, = [v for v in get_notifications(db, actor)['items'] if v['task_id'] == key]
        return row

    initial = notice()
    assert initial['kind'] == 'review'
    mark(db, actor, initial['id'], 'read')
    if prior != 'normal':
        patch_user('alice', dict(role='viewer'), actor, db)
        blocked = notice()
        assert blocked['kind'] == 'coordination'
        mark(db, actor, blocked['id'], prior)
    twice(db)
    assert len(calls) == int(prior == 'normal')
    if prior != 'normal':
        assert note.status == 'preview' and note.attempts == 0
    plan = offboarding.preview_offboarding(db, actor, 'alice')
    assert not plan['blockers'] and {r['id'] for r in plan['tasks']} == {key}
    args = ('alice', 'recheck', plan['preview_version'], {key: 'bob'})
    result = offboarding.confirm_offboarding(db, actor, *args)
    assert result['status'] == 'complete', result
    assert result == offboarding.confirm_offboarding(db, actor, *args)
    db.rollback()  # 重放只读取回执，结束这个请求持有的写锁，再由独立出箱会话处理。
    assert 'accept' in mgr.get_task(key)['allowed_actions']
    restored = notice()
    assert restored['kind'] == 'review' and restored['delivery_id'] == initial['delivery_id']
    assert restored['read'] == (prior == 'normal') and not restored['later']
    if channel == 'mail':
        twice(db)
        assert calls == [admin.email] and note.status == 'sent' and note.attempts == 1
    else:
        mark(db, actor, restored['id'], 'read')
        patch_project('project', dict(status='active'), actor, db)
        final = notice()
        assert final['id'] == restored['id'] and final['read']


def test_transfer_retry_only_after_replacement_succeeds(routed, monkeypatch):
    db, mgr, admin, _, _ = routed
    _, task, note, calls = setup(routed, monkeypatch)
    actor = principal_for_user(admin)
    key = task['id']
    patch_user('alice', dict(role='viewer'), actor, db)
    twice(db)
    assert not calls and note.status == 'preview' and note.attempts == 0

    def transfer(request):
        plan = offboarding.preview_offboarding(db, actor, 'alice')
        return offboarding.confirm_offboarding(db, actor, 'alice', request, plan['preview_version'], {key: 'bob'})

    replace = offboarding._transfer

    def fail_after_changes(*args):
        replace(*args)
        raise AppError('VERSION_CONFLICT', '模拟接替人变化', 409)

    with monkeypatch.context() as patch:
        patch.setattr(offboarding, '_transfer', fail_after_changes)
        result = transfer('incomplete')
    assert result['status'] == 'retry' and key in result['pending']
    assert mgr.get_task(key)['assignee_id'] == 'alice'
    twice(db)
    assert not calls and note.status == 'preview' and note.attempts == 0
    assert transfer('complete')['status'] == 'complete'
    twice(db)
    assert mgr.get_task(key)['assignee_id'] == 'bob'
    assert calls == [admin.email] and note.attempts == 1


def test_transfer_never_redirects_review_mail(routed, monkeypatch):
    db, mgr, admin, _, _ = routed
    actor = principal_for_user(admin)
    item = mgr.create_task(dict(title=TITLE, type='ticket', project_id='project', owner_team_id='team',
                                assignee_id='bob', acceptor_id='alice', owner_ids=['alice']))
    task = act(mgr, act(mgr, act(mgr, item, 'publish'), 'start'), 'submit', summary='接替前送验')
    key = task['id']
    note = db.scalar(select(Notification).where(Notification.dedupe_key.startswith(f'task:{key}:submit:')))
    assert note.status == 'pending' and note.recipient_user_id == 'alice'
    calls = []
    monkeypatch.setattr(mail, 'send_message', lambda acc, who, subject, body, **kw: calls.append(who))
    patch_user('alice', dict(role='viewer'), actor, db)
    twice(db)
    assert not calls and note.status == 'preview'
    plan = offboarding.preview_offboarding(db, actor, 'alice')
    result = offboarding.confirm_offboarding(db, actor, 'alice', 'replace', plan['preview_version'], {key: 'admin'})
    assert result['status'] == 'complete'
    twice(db)
    assert not calls and note.status == 'cancelled' and note.recipient_user_id == 'alice'
    notice, = [v for v in get_notifications(db, actor)['items'] if v['task_id'] == key]
    assert notice['kind'] == 'review' and not notice['read']
