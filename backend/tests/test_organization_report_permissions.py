"""区分禁止登录和收回管理权，调度、出箱和查看订阅各自检查当前权限。"""
import pytest
from sqlalchemy import select

from test_api import api_ctx
from test_daily_reports import sender
from task_center.core import database
from task_center.core.errors import AppError
from task_center.integrations import mail
from task_center.integrations.records import MailAccount, Notification, ReportSnapshot, ReportSubscription
from task_center.integrations.report_delivery import deliver_period
from task_center.models import ProjectMember, TeamMember, User

SUBSCRIPTIONS = '/api/v1/report-subscriptions'
PERIODS = [('daily', '2026-12-14'), ('weekly', '2026-12-14'), ('monthly', '2026-12-01')]


@pytest.fixture
def delivery(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    with factory() as db:
        for uid in ('admin', 'alice', 'bob'):
            user = db.get(User, uid)
            user.username = user.email  # 保留测试登录名，使用可验证的合成邮箱。
            user.email = f'{uid}@example.org'
            user.email_verified = True
        db.get(User, 'alice').role = 'manager'
        for model in (TeamMember, ProjectMember):
            db.scalar(select(model).filter_by(user_id='alice')).role = 'manager'
        sender(db)
        db.scalar(select(MailAccount)).owner_id = 'alice'
        db.commit()
    sent = []
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setattr(mail, 'send_message', lambda account, recipient, title, body, **kwargs: sent.append(recipient))
    return client, login, factory, sent


def subscribe(client, kind, cadence, **options):
    data = dict(team_id='team', report_type=kind, cadence=cadence, **options)
    response = client.post(SUBSCRIPTIONS, json=data)
    assert response.status_code == 200, response.text
    return response.json()['id']


def queue(factory, sid, period='2026-12-14'):
    with factory() as db:
        deliver_period(db, db.get(ReportSubscription, sid), period)
        note = db.scalar(select(Notification).filter_by(subscription_id=sid))
        assert note and note.status == 'pending'
        return note.id


def change_user(client, login, uid, **changes):
    login('admin')
    result = client.patch('/api/v1/users/' + uid, json=changes)
    assert result.status_code == 200, result.text


@pytest.mark.parametrize('cadence,period', PERIODS)
@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_disabled_login_keeps_scheduled_reports_and_sender(delivery, kind, cadence, period):
    client, login, factory, sent = delivery
    login('alice')
    sid = subscribe(client, kind, cadence, self_service=True)
    change_user(client, login, 'alice', active=False)
    result = client.post('/api/v1/auth/login', json={'identifier': 'alice@example.local', 'password': 'Test123!'})
    assert result.status_code == 401
    note_id = queue(factory, sid, period)
    mail.process_outbox()
    mail.process_outbox()
    assert sent == ['alice@example.org']
    with factory() as db:
        assert db.get(Notification, note_id).status == 'sent'
        assert db.query(ReportSnapshot).count() == 1


def test_viewer_cannot_inspect_or_modify_delegated_personal_subscriptions(delivery):
    client, login, factory, _ = delivery
    login('admin')
    sid = subscribe(client, 'personal', 'weekly', subject_user_ids=['bob'])
    queue(factory, sid)
    change_user(client, login, 'alice', role='viewer')
    login('alice')
    result = client.get(SUBSCRIPTIONS)
    assert result.status_code == 200 and result.json() == []
    assert client.get(SUBSCRIPTIONS + '/options').json() == {'personal_team_ids': [], 'team_ids': []}
    assert client.patch(f'{SUBSCRIPTIONS}/{sid}', json={'enabled': False}).status_code == 403
    assert client.post(SUBSCRIPTIONS, json={'team_id': 'team', 'self_service': True}).status_code == 403


def test_viewer_cannot_continue_own_existing_subscription(delivery):
    client, login, factory, sent = delivery
    login('alice')
    sid = subscribe(client, 'personal', 'monthly', self_service=True)
    note_id = queue(factory, sid, '2026-12-01')
    change_user(client, login, 'alice', role='viewer')
    with factory() as db:
        with pytest.raises(AppError) as error:
            deliver_period(db, db.get(ReportSubscription, sid), '2027-01-01')
        assert error.value.code == 'FORBIDDEN'
        assert db.query(ReportSnapshot).count() == 1
    mail.process_outbox()
    with factory() as db:
        assert not sent and db.get(Notification, note_id).status == 'needs_attention'


@pytest.mark.parametrize('cadence', ['daily', 'weekly'])
@pytest.mark.parametrize('scenario', ['personal_owner', 'team_owner', 'team_recipient', 'personal_recipient'])
def test_outbox_rechecks_viewer_owner_and_recipient_separately(delivery, scenario, cadence):
    client, login, factory, sent = delivery
    login('alice' if scenario.endswith('owner') else 'admin')
    if scenario.startswith('personal'):
        sid = subscribe(client, 'personal', cadence, subject_user_ids=['bob'])
    else:
        target = 'admin' if scenario == 'team_owner' else 'alice'
        sid = subscribe(client, 'team', cadence, recipients=[f'{target}@example.org'])
    note_id = queue(factory, sid)
    personal_recipient = scenario == 'personal_recipient'
    change_user(client, login, 'bob' if personal_recipient else 'alice', role='viewer')
    mail.process_outbox()
    with factory() as db:
        note = db.get(Notification, note_id)
        if personal_recipient:
            # 成员仍在授权团队与项目内，可以接收别人代设的本人报告。
            assert sent == ['bob@example.org'] and note.status == 'sent'
        else:
            assert not sent and note.status == 'needs_attention' and note.attempts == 0


@pytest.mark.parametrize('cadence,period', PERIODS)
@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_viewer_can_read_history_without_saving_or_sending(delivery, cadence, period, kind):
    client, login, factory, sent = delivery
    login('admin')
    path = '/api/v1/reports/' + ('daily' if cadence == 'daily' else 'stage')
    params = {'team_id': 'team', 'report_type': kind}
    if kind == 'personal':
        params['user_id'] = 'bob'
    if cadence != 'daily':
        params['cadence'] = cadence
    request = dict(params, date=period)
    saved = client.post(path + '/generate', json=request)
    assert saved.status_code == 200, saved.text
    sid = saved.json()['snapshot_id']
    change_user(client, login, 'alice', role='viewer')
    login('alice')
    assert client.post(path + '/generate', json=request).status_code == 403
    assert client.post(path + '/autosave', json=request).status_code == 403
    assert client.get(path + '/history', params=params).json()[0]['snapshot_id'] == sid
    query = dict(request, snapshot_id=sid)
    report = client.get(path, params=query)
    assert report.status_code == 200 and not report.json().get('can_generate')
    if cadence != 'daily':
        export = client.get(path + '/export', params=dict(query, format='docx'))
        assert export.status_code == 200 and export.content.startswith(b'PK')
    with factory() as db:
        assert db.query(ReportSnapshot).count() == 1
        assert not db.query(Notification).count() and not sent
