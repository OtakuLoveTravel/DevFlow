"""受控 SMTP 出口与真实任务/MCP 服务的派发、回报和授权回归。"""
import pytest
from sqlalchemy import select

from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.extended import list_notifications, retry_notification
from task_center.integrations import mail
from task_center.integrations.records import MailAccount, Notification
from task_center.models import Project, ProjectMember, Task, Team, User, UserWorkspace
from task_center.services import TaskService
from test_api import api_ctx, make_task
from test_extended import ext_ctx, ext_draft


def act(service, task, action, **body):
    return service.action(task['id'], action, {'expected_version': task['version'], **body})


@pytest.fixture
def routed(ext_ctx, monkeypatch):
    db, admin, alice, bob, factory, _ = ext_ctx
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://test.example')
    monkeypatch.setattr(mail, 'send_message', lambda *args: pytest.fail('未声明的 SMTP 调用'))
    sender = MailAccount(owner_id=admin.id, email='sender@test', smtp_host='smtp.qq.com',
                         status='active', verified_at='2026-12-11', team_ids=['team'])
    db.add(sender)
    db.flush()
    db.get(Team, 'team').default_mail_account_id = sender.id
    db.commit()
    return db, TaskService(db, principal_for_user(admin)), admin, alice, bob


def test_publish_reassign_and_two_deliveries_have_distinct_recipients_and_no_private_data(routed):
    db, manager, admin, alice, bob = routed
    draft = manager.create_task(dict(title='统计导出', project_id='project', owner_team_id='team',
                                     assignee_id='alice', acceptor_id='admin', due_date='2026-12-20',
                                     description='/secret/source', acceptance_criteria='对账', deliverable='表格'))
    assert not db.scalar(select(Notification))
    task = act(manager, draft, 'publish')
    mail.enqueue_notification(db, db.get(Task, task['id']), 'publish')
    task = act(manager, task, 'reassign', assignee_id='bob', reason='/secret/reason')
    task = act(manager, task, 'start')
    task = act(manager, task, 'submit', summary='/secret/first')
    task = act(manager, task, 'reject', reason='/secret/reject')
    act(manager, task, 'submit', summary='/secret/second')
    notes = list(db.scalars(select(Notification).order_by(Notification.created_at)))
    assert [(n.dedupe_key.split(':')[2], n.recipient_user_id) for n in notes] == [
        ('publish', 'alice'), ('reassign', 'alice'), ('reassign', 'bob'),
        ('submit', 'admin'), ('reject', 'bob'), ('submit', 'admin')]
    for note in notes:
        assert all(s in note.body for s in [
            '项目', '统计导出', '2026-12-20', 'https://test.example/tasks/' + task['id']])
        assert task['number'] not in note.subject + note.body
        assert '/secret/' not in note.body
    assert '发布' in notes[0].subject and '改派' in notes[1].subject
    assert notes[1].body != notes[2].body and '送验' in notes[3].subject and '退回' in notes[4].subject
    assert notes[2].status == 'preview' and '收件' in notes[2].error


def test_unassigned_even_with_collaborators_does_not_broadcast(routed):
    db, manager, *_ = routed
    draft = manager.create_task(dict(title='待认领', project_id='project', owner_team_id='team',
                                     collaborator_ids=['bob'], acceptance_criteria='对账', deliverable='表格'))
    act(manager, draft, 'publish')
    assert not db.scalar(select(Notification))


def test_old_assignment_notice_stops_and_revoked_member_cannot_read_queue(routed, monkeypatch):
    db, manager, admin, alice, bob = routed
    bob.email_verified = True
    task = act(manager, ext_draft(db, admin), 'publish')
    act(manager, task, 'reassign', assignee_id=bob.id, reason='换人')
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda account, recipient, subject, body: sent.append(subject))
    mail.process_outbox()
    db.expire_all()
    assert len(sent) == 2 and all('改派' in subject for subject in sent)
    assert all('body' not in row for row in list_notifications(db, principal_for_user(alice)))
    db.query(ProjectMember).filter_by(user_id='alice').delete()
    db.commit()
    assert list_notifications(db, principal_for_user(alice)) == []


@pytest.mark.parametrize('failure,expected', [('MAIL_UNCERTAIN', 'uncertain'), ('MAIL_SEND_FAILED', 'retry')])
def test_mail_failure_status_and_recovery_after_sender_configuration(ext_ctx, monkeypatch, failure, expected):
    db, admin, alice, _, factory, _ = ext_ctx
    monkeypatch.setattr(database, 'SessionLocal', factory)
    act(TaskService(db, principal_for_user(admin)), ext_draft(db, admin), 'publish')
    note = db.scalar(select(Notification))
    assert note.status == 'preview' and '未配置' in note.error
    sender = MailAccount(owner_id=admin.id, email='sender@test', smtp_host='smtp.qq.com',
                         status='active', verified_at='2026-12-11', team_ids=['team'])
    db.add(sender)
    db.flush()
    db.get(Team, 'team').default_mail_account_id = sender.id
    db.commit()
    retry_notification(note.id, db, principal_for_user(admin))

    def fail(*args):
        raise AppError(failure, '受控异常', 503)

    monkeypatch.setattr(mail, 'send_message', fail)
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    assert note.status == expected and note.attempts == 1
    if expected == 'uncertain':
        with pytest.raises(AppError):
            retry_notification(note.id, db, principal_for_user(admin))


def test_dispatch_status_no_address_and_no_cross_project_access(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    draft = make_task(client)
    with factory() as db:
        act(TaskService(db, principal_for_user(db.get(User, 'admin'))), draft, 'publish')
    login('alice')
    path = f"/api/v1/tasks/{draft['id']}/dispatch"
    result = client.get(path)
    assert result.status_code == 200
    assert '@' not in result.text and 'dedupe_key' not in result.text
    assert result.json()[0]['status'] == 'preview' and '收件' in result.json()[0]['error']
    with factory() as db:
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
    assert client.get(path).status_code == 404


@pytest.fixture
def subscription(api_ctx, monkeypatch):
    client, login, factory, _ = api_ctx
    monkeypatch.setattr(database, 'SessionLocal', factory)
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://test.example')
    login('admin')
    draft = make_task(client)
    with factory() as db:
        actor = principal_for_user(db.get(User, 'admin'))
        service = TaskService(db, actor)
        task = act(service, draft, 'publish')
        executor = TaskService(db, principal_for_user(db.get(User, 'alice')))
        task = act(executor, task, 'set_ai_execution', ai_execution_confirmed=True, ai_instructions='修复导出并对账')
        db.get(Project, 'project').git_url = 'https://example.test/repo.git'
        db.add(UserWorkspace(user_id='alice', project_id='project', local_directory='/secret/alice'))
        key = issue_credential(db, actor, dict(name='甲的执行器', user_id='alice', project_ids=['project'],
            scopes=['tasks:read', 'tasks:claim', 'tasks:write', 'results:submit']))
    login('alice')
    return client, factory, task, key


def test_subscription_shows_gaps_by_credential_and_filters_membership(subscription):
    client, factory, task, key = subscription
    response = client.get('/api/v1/automation?project_id=project')
    assert response.status_code == 200
    assert key['token'] not in response.text and '/secret/' not in response.text
    assert response.json()['subscription_url'] == 'https://test.example/agent-subscription'
    assert response.json()['tasks'][0]['phase'] == 'ready'
    assert client.get('/api/v1/automation?project_id=secret').status_code == 403
    assert client.get('/api/v1/automation?customer_id=other').json()['tasks'] == []

    def gaps():
        return ' '.join(client.get('/api/v1/automation').json()['tasks'][0]['gaps'])

    with factory() as db:
        cred = db.get(AgentCredential, key['id'])
        cred.scopes = ['tasks:read']
        db.commit()
        assert '领取' in gaps()
        cred.task_types = ['document']
        db.commit()
        assert '类型' in gaps()
        cred.active = False
        db.query(UserWorkspace).delete()
        db.commit()
        assert '凭证' in gaps() and '工作区' in gaps()
        service = TaskService(db, principal_for_user(db.get(User, 'admin')))
        act(service, task, 'set_execution_mode', execution_mode='remote')
        assert '远程' in gaps()
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
    assert client.get('/api/v1/automation').json()['tasks'] == []


def test_subscription_does_not_suggest_upgrading_a_plugin_or_oauth_grant(subscription):
    client, factory, _, key = subscription
    with factory() as db:
        actor = principal_for_user(db.get(User, 'alice'))
        db.get(AgentCredential, key['id']).active = False
        read = dict(user_id='alice', project_ids=['project'], scopes=['tasks:read', 'workbench:read'])
        issue_credential(db, actor, dict(read, name='DevFlow · codex'), paired=True)
        issue_credential(db, actor, dict(read, name='只读授权'), oauth_expiry='2099-01-01T00:00:00+00:00')
        db.commit()
    panel = client.get('/api/v1/automation').json()
    assert panel['projects'][0]['credentials'] == []
    assert panel['tasks'][0]['remedies'] == [{'action': 'credential', 'label': '缺少有效的本人凭证'}]

    with factory() as db:
        db.get(AgentCredential, key['id']).active = True
        db.commit()
    panel = client.get('/api/v1/automation').json()
    assert [row['name'] for row in panel['projects'][0]['credentials']] == ['甲的执行器']
    assert panel['tasks'][0]['phase'] == 'ready'


def test_workbench_stage_lookup_skips_duplicate_page_actions_and_private_metadata(subscription, monkeypatch):
    from task_center.automation import subscription_overview

    client, factory, task, key = subscription
    panel = client.get('/api/v1/automation').json()['tasks'][0]
    fields = ('id', 'phase', 'gaps', 'handoff_state', 'lease_expires_at', 'blocked_reason', 'last_report')
    with factory() as db:
        actor = principal_for_user(db.get(User, 'alice'))
        monkeypatch.setattr(TaskService, 'task_actions', lambda *_: pytest.fail('工作台已按当前身份核对任务操作'))
        result = subscription_overview(db, actor, None, None, None, stages_only=True)
        assert result == {'tasks': [{field: panel[field] for field in fields}]}
        assert result['tasks'][0]['id'] == task['id']
        assert key['token'] not in str(result)


def test_real_claim_progress_submission_and_replay_are_visible_without_auto_acceptance(subscription):
    client, factory, task, key = subscription

    def current():
        return client.get('/api/v1/automation').json()['tasks'][0]

    token = key['token']
    claim = dispatch(token, 'claim_task', dict(task_id=task['id'], expected_version=task['version'], request_id='take'))['data']
    assert current()['phase'] == 'claimed'
    common = dict(task_id=task['id'], lease_id=claim['lease_id'])
    result = dispatch(token, 'update_progress', dict(**common, expected_version=claim['version'],
                      request_id='progress', progress=40, note='验证中'))['data']
    running = current()
    assert running['phase'] == 'running' and running['last_report']['note'] == '验证中'
    args = dict(**common, expected_version=result['version'], request_id='submission',
                summary='已修复导出', test_evidence='对账通过')
    for _ in range(2):
        dispatch(token, 'submit_result', args)
    pending = current()
    assert pending['phase'] == 'review' and pending['delivery']['test_evidence'] == '对账通过'
    assert pending['delivery']['version'] == 1 and pending['status'] == 'pending_review'
    with factory() as db:
        assert db.query(Notification).filter_by(recipient_user_id='admin').count() == 1


def test_old_lease_and_progress_do_not_imply_client_running_after_revocation(subscription):
    client, factory, task, key = subscription
    claim = dispatch(key['token'], 'claim_task', dict(task_id=task['id'], expected_version=task['version'], request_id='take'))['data']
    with factory() as db:
        service = TaskService(db, principal_for_user(db.get(User, 'alice')))
        act(service, claim, 'set_ai_execution', ai_execution_confirmed=False)
        assert not db.get(TaskLease, claim['lease_id']).active
    response = client.get('/api/v1/automation')
    assert response.status_code == 200
    row = response.json()['tasks'][0]
    assert row['phase'] == 'missing' and '确认' in ' '.join(row['gaps'])
    with pytest.raises(AppError):
        dispatch(key['token'], 'update_progress', dict(task_id=task['id'], lease_id=claim['lease_id'],
                 request_id='late', expected_version=claim['version'], progress=60, note='过期'))


def test_missing_address_fixed_without_duplicate_and_changed_sender_route_stops_delivery(routed, monkeypatch):
    db, manager, admin, alice, _ = routed
    alice.email = None
    task = act(manager, ext_draft(db, admin), 'publish')
    note = db.scalar(select(Notification))
    assert note.status == 'preview' and '收件地址未配置' in note.error
    alice.email = 'updated@test'
    alice.email_verified = True
    db.commit()
    retry_notification(note.id, db, principal_for_user(admin))
    assert note.recipient == 'updated@test'
    mail.enqueue_notification(db, db.get(Task, task['id']), 'publish')
    assert db.query(Notification).count() == 1
    db.get(Team, 'team').default_mail_account_id = None
    db.commit()
    mail.process_outbox()
    db.expire_all()
    assert note.status == 'needs_attention' and '路由' in note.error


def test_invalid_public_address_neither_aborts_publish_nor_leaks_credentials(routed, monkeypatch):
    db, manager, admin, *_ = routed
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://token:secret@[invalid')
    act(manager, ext_draft(db, admin), 'publish')
    note = db.scalar(select(Notification))
    assert 'secret' not in note.body and note.status == 'preview'
    assert '公开地址' in note.error


def test_expired_lease_old_callback_never_counts_as_new_execution(subscription):
    client, factory, task, key = subscription
    token = key['token']
    claim = dispatch(token, 'claim_task', dict(task_id=task['id'], expected_version=task['version'], request_id='take'))['data']
    result = dispatch(token, 'update_progress', dict(task_id=task['id'], lease_id=claim['lease_id'],
                      expected_version=claim['version'], request_id='old', progress=40, note='先前进展'))['data']
    with factory() as db:
        db.get(TaskLease, claim['lease_id']).expires_at = '2001-01-01T00:00:00+00:00'
        db.commit()
    row = client.get('/api/v1/automation').json()['tasks'][0]
    assert row['phase'] == 'ready' and not row['lease_expires_at']
    with pytest.raises(AppError):
        dispatch(token, 'update_progress', dict(task_id=task['id'], lease_id=claim['lease_id'],
                 expected_version=result['version'], request_id='late', progress=60, note='过期回填'))
    dispatch(token, 'claim_task', dict(task_id=task['id'], expected_version=result['version'], request_id='new'))
    row = client.get('/api/v1/automation').json()['tasks'][0]
    assert row['phase'] == 'claimed' and row['last_report']['note'] == '先前进展'


def test_multiple_incomplete_keys_do_not_imply_execution_and_paused_project_blocks(subscription):
    client, factory, task, key = subscription
    with factory() as db:
        cred = db.get(AgentCredential, key['id'])
        cred.scopes = ['tasks:read', 'tasks:claim']
        issue_credential(db, principal_for_user(db.get(User, 'admin')), dict(
            name='仅回报', user_id='alice', project_ids=['project'], scopes=['tasks:write', 'results:submit']))
        row = client.get('/api/v1/automation').json()['tasks'][0]
        assert row['phase'] == 'missing' and '凭证' in ' '.join(row['gaps'])
        cred.scopes = ['tasks:read', 'tasks:claim', 'tasks:write', 'results:submit']
        db.get(Project, 'project').status = 'paused'
        db.commit()
    row = client.get('/api/v1/automation').json()['tasks'][0]
    assert row['phase'] == 'missing' and '项目已暂停' in row['gaps']
    with pytest.raises(AppError):
        dispatch(key['token'], 'claim_task', dict(task_id=task['id'], expected_version=task['version'], request_id='take'))


@pytest.mark.parametrize('kind,shared,linked,needs_read', [
    ('source', True, False, True),
    ('source', True, True, True),
    ('source', False, False, False),
    ('template', False, False, True),
    ('output', True, False, False),
])
def test_automation_checks_input_read_permission_without_exposing_private_files(subscription, kind, shared, linked, needs_read):
    from task_center.models import File, TaskFile

    client, factory, task, key = subscription
    with factory() as db:
        file = File(id='input', filename='不可显示的文件名', created_by='admin', kind=kind, ready=True,
                    task_id=None if linked else task['id'], shared=shared and not linked)
        db.add(file)
        db.flush()
        if linked:
            db.add(TaskFile(task_id=task['id'], file_id=file.id, shared=shared))
        db.commit()
    reply = client.get('/api/v1/automation')
    assert '不可显示的文件名' not in reply.text
    row = reply.json()['tasks'][0]
    assert ('读取任务材料' in ' '.join(row['gaps'])) == needs_read
    assert row['phase'] == ('missing' if needs_read else 'ready')
    with factory() as db:
        cred = db.get(AgentCredential, key['id'])
        cred.scopes = [*cred.scopes, 'files:read']
        db.commit()
    assert client.get('/api/v1/automation').json()['tasks'][0]['phase'] == 'ready'


@pytest.mark.parametrize('change', ['pause_project', 'repository', 'return_for_changes', 'source', 'linked_source'])
def test_live_workflow_changes_invalidate_previous_claim(subscription, change):
    from task_center.api import patch_file, patch_project
    from task_center.models import File, TaskFile

    client, factory, task, key = subscription
    linked = change == 'linked_source'
    if change in ('source', 'linked_source'):
        with factory() as db:
            db.add(File(id='document', kind='source', filename='需求.md', ready=True, shared=True,
                        created_by='admin', task_id=None if linked else task['id']))
            db.flush()
            if linked:
                db.add(TaskFile(task_id=task['id'], file_id='document', shared=True))
            db.commit()
    claim = dispatch(key['token'], 'claim_task', dict(task_id=task['id'], expected_version=task['version'], request_id='take'))['data']
    with factory() as db:
        admin = principal_for_user(db.get(User, 'admin'))
        service = TaskService(db, admin)
        patch_project('project', {'git_url': db.get(Project, 'project').git_url}, admin, db)
        assert db.get(TaskLease, claim['lease_id']).active
        if change == 'pause_project':
            patch_project('project', {'status': 'paused'}, admin, db)
            patch_project('project', {'status': 'active'}, admin, db)
        elif change == 'repository':
            patch_project('project', {'git_url': 'https://example.test/another.git'}, admin, db)
        elif change == 'return_for_changes':
            submitted = act(service, claim, 'submit', summary='手工送验')
            act(service, submitted, 'reject', reason='退回')
        else:
            patch_file('document', {'shared': False, 'task_id': task['id']}, admin, db)
        assert not db.get(TaskLease, claim['lease_id']).active
        current = db.get(Task, task['id']).version
    assert client.get('/api/v1/automation').json()['tasks'][0]['phase'] != 'claimed'
    with pytest.raises(AppError):
        dispatch(key['token'], 'update_progress', dict(task_id=task['id'], lease_id=claim['lease_id'],
                 request_id='late', expected_version=current, progress=70, note='过期'))


@pytest.mark.parametrize('final_action', ['submit', 'reject', 'accept', 'pause', 'cancel'])
def test_delayed_dispatch_only_requests_action_on_the_current_delivery(routed, monkeypatch, final_action):
    db, manager, admin, alice, bob = routed
    bob.email_verified = True
    task = act(manager, ext_draft(db, admin), 'publish')
    task = act(manager, task, 'reassign', assignee_id=bob.id, reason='第一轮换人')
    task = act(manager, task, 'reassign', assignee_id=alice.id, reason='重新分工')
    task = act(manager, task, 'start')
    task = act(manager, task, 'submit', summary='第一版')
    task = act(manager, task, 'reject', reason='请补交')
    task = act(manager, task, 'submit', summary='第二版')
    if final_action != 'submit':
        task = act(manager, task, final_action, reason='复核')
    # 登记测试会更新任务版本，但验收人和待验的交付版本都没变。
    if final_action == 'submit':
        act(manager, task, 'record_test', note='最新测试结果')
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda account, recipient, subject, body: sent.append(recipient))
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    notes = list(db.scalars(select(Notification).order_by(Notification.created_at)))
    assert len(notes) == (9 if final_action == 'reject' else 8)
    assert sent == {'submit':[admin.email], 'reject':[alice.email]}.get(final_action, [])
    if sent:
        assert notes.pop().status == 'sent'
    assert all(n.status == 'preview' and '失效' in n.error for n in notes)
    with pytest.raises(AppError) as error:
        retry_notification(notes[-1].id, db, principal_for_user(admin))
    assert error.value.code == 'MAIL_TASK_STALE'


def test_return_to_previous_assignee_keeps_only_the_latest_reassignment_pair(routed, monkeypatch):
    db, manager, admin, alice, bob = routed
    bob.email_verified = True
    task = act(manager, ext_draft(db, admin), 'publish')
    task = act(manager, task, 'reassign', assignee_id=bob.id, reason='换人')
    act(manager, task, 'reassign', assignee_id=alice.id, reason='交回')
    # 模拟存量排队记录使用邮箱作为键尾。
    for note in db.scalars(select(Notification)):
        note.dedupe_key = ':'.join(note.dedupe_key.split(':')[:4] + [note.recipient])
    db.commit()
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda account, recipient, subject, body: sent.append((recipient, body)))
    mail.process_outbox()
    db.expire_all()
    assert len(sent) == 2
    assert '接手' in dict(sent)[alice.email] and '无需继续执行' in dict(sent)[bob.email]
    assert db.query(Notification).filter_by(status='preview').count() == 3


@pytest.mark.parametrize('action', ['pause', 'cancel', 'start', 'project_pause'])
def test_inactive_or_already_started_publication_cannot_retry(routed, action):
    db, manager, admin, *_ = routed
    task = act(manager, ext_draft(db, admin), 'publish')
    note = db.scalar(select(Notification))
    note.status = 'failed'
    if action == 'project_pause':
        db.get(Project, 'project').status = 'paused'
        db.commit()
    else:
        act(manager, task, action, reason='安排调整')
    with pytest.raises(AppError) as error:
        retry_notification(note.id, db, principal_for_user(admin))
    assert error.value.code == 'MAIL_TASK_STALE' and note.status == 'failed'


def _pause_review(routed):
    db, manager, admin, _, bob = routed
    bob.email_verified = True
    draft = ext_draft(db, admin, title='暂停待验收通知')
    current = db.get(Task, draft['id'])
    current.acceptor_id, current.due_date = bob.id, '2000-01-01'
    db.commit()
    task = act(manager, draft, 'publish')
    task = act(manager, task, 'start')
    task = act(manager, task, 'submit', summary='送验初版')
    note = db.scalar(select(Notification).where(Notification.dedupe_key.startswith(f"task:{task['id']}:submit:")))
    return act(manager, task, 'pause', reason='需求暂缓'), note


@pytest.mark.parametrize('check_while_paused', [False, True])
def test_resume_review_restores_unattempted_original_notification_once(routed, monkeypatch, check_while_paused):
    db, manager, admin, _, bob = routed
    task, note = _pause_review(routed)
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda account, to, subject, body: sent.append((to, body)))
    if check_while_paused:
        mail.process_outbox()
        db.expire_all()
        assert not sent and note.status == 'preview' and note.attempts == 0
        with pytest.raises(AppError) as denied:
            retry_notification(note.id, db, principal_for_user(admin))
        assert denied.value.code == 'MAIL_TASK_STALE'
        db.rollback()
    resumed = act(manager, task, 'resume')
    assert resumed['status'] == 'pending_review'
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    assert len(sent) == 1 and sent[0][0] == bob.email
    assert resumed['due_date'] in sent[0][1] and '2000-01-01' not in sent[0][1]
    assert note.status == 'sent' and note.attempts == 1 and db.query(Notification).count() == 2
    act(manager, act(manager, resumed, 'pause', reason='再次暂缓'), 'resume')
    mail.process_outbox()
    assert len(sent) == 1


@pytest.mark.parametrize('change', ['sent', 'uncertain', 'attempted', 'assignee', 'acceptor', 'delivery', 'project', 'email'])
def test_resume_review_cannot_reopen_replaced_or_attempted_notice(routed, change):
    from task_center.models import Delivery

    db, manager, admin, _, bob = routed
    task, note = _pause_review(routed)
    mail.process_outbox()
    db.expire_all()
    if change == 'sent':
        note.status, note.attempts, note.sent_at = 'sent', 1, '2026-12-01T12:00:00Z'
    elif change == 'uncertain':
        note.status, note.attempts = 'uncertain', 1
    elif change == 'attempted':
        note.attempts = 1
    elif change == 'assignee':
        task = act(manager, task, 'reassign', assignee_id=bob.id, reason='已换人')
    elif change == 'acceptor':
        db.get(Task, task['id']).acceptor_id = admin.id
    elif change == 'delivery':
        db.scalar(select(Delivery).filter_by(task_id=task['id'])).version += 1
    elif change == 'project':
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id=bob.id)))
    else:
        bob.email = 'changed@test'
    db.commit()
    original = note.status
    act(manager, task, 'resume')
    mail.process_outbox()
    db.expire_all()
    assert note.status == original
    if change not in ('sent', 'uncertain', 'email'):
        with pytest.raises(AppError):
            retry_notification(note.id, db, principal_for_user(admin))


def test_resume_review_handles_resume_while_worker_is_marking_the_paused_notice(routed, monkeypatch):
    db, _, admin, _, bob = routed
    task, note = _pause_review(routed)
    sent = []
    original = mail.check_recipient_scope

    def interleave(worker, row, user, **options):
        try:
            return original(worker, row, user, **options)
        except AppError:
            if row.id == note.id:
                with database.SessionLocal() as request:
                    act(TaskService(request, principal_for_user(admin)), task, 'resume')
            raise

    monkeypatch.setattr(mail, 'check_recipient_scope', interleave)
    monkeypatch.setattr(mail, 'send_message', lambda account, to, *args: sent.append(to))
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    assert sent == [bob.email] and note.status == 'sent' and note.attempts == 1


@pytest.mark.parametrize('case', ['transient', 'paused_check', 'unknown', 'paused_again', 'paused_during_attempt'])
def test_submission_retries_only_for_attempts_started_after_latest_resume(routed, monkeypatch, case):
    db, manager, _, _, bob = routed
    paused, note = _pause_review(routed)
    if case == 'paused_check':
        mail.process_outbox()
        db.expire_all()
        assert note.status == 'preview' and not note.attempts
    resumed = act(manager, paused, 'resume')
    recipients = []

    def pause_and_resume():
        act(manager, act(manager, resumed, 'pause', reason='再次暂缓'), 'resume')

    def send(account, recipient, subject, body):
        recipients.append(recipient)
        if len(recipients) > 1:
            return
        if case == 'unknown':
            raise AppError('MAIL_UNCERTAIN', '服务器接收结果未知', 503)
        if case == 'paused_during_attempt':
            pause_and_resume()
        raise AppError('MAIL_CONNECT_FAILED', '连接超时，邮件未送达', 503)

    monkeypatch.setattr(mail, 'send_message', send)
    mail.process_outbox()
    db.expire_all()
    assert note.status == ('uncertain' if case == 'unknown' else 'retry') and note.attempts == 1
    if case == 'paused_again':
        pause_and_resume()
    note.next_attempt_at = None
    db.commit()
    mail.process_outbox()
    mail.process_outbox()
    db.expire_all()
    if case in ('transient', 'paused_check'):
        assert note.status == 'sent' and recipients == [bob.email, bob.email] and note.attempts == 2
    else:
        assert note.status == ('uncertain' if case == 'unknown' else 'preview')
        assert recipients == [bob.email]


def test_task_mail_follows_recipient_language(routed):
    db, manager, admin, alice, bob = routed
    db.get(User, alice.id).locale = 'en-US'
    draft = manager.create_task(dict(title='统计导出', project_id='project', owner_team_id='team',
                                     assignee_id='alice', acceptor_id='admin', due_date='2026-12-20',
                                     description='导出', acceptance_criteria='对账', deliverable='表格'))
    task = act(manager, draft, 'publish')
    act(manager, task, 'reassign', assignee_id='bob', reason='交接')
    notes = list(db.scalars(select(Notification).order_by(Notification.created_at)))
    assert 'Task assigned' in notes[0].subject and '统计导出' in notes[0].subject
    assert 'View task: https://test.example/' in notes[0].body
    assert 'no longer' in notes[1].body
    assert '查看任务：' in notes[2].body
    assert 'Task details' in notes[0].body and '对账' in notes[0].body
    assert '表格' not in notes[1].body
    assert '任务详情' in notes[2].body and '表格' in notes[2].body


def test_subscription_inline_remedies_match_customer_and_permissions(subscription):
    from task_center.models import Customer, ProjectCustomer
    client, factory, task, _ = subscription
    with factory() as db:
        db.add(Customer(id='cust',name='分支测试'))
        db.flush()
        db.add(ProjectCustomer(project_id='project',customer_id='cust',git_branch=''))
        db.get(Task,task['id']).customer_id='cust'
        db.get(Project,'project').git_url=''
        db.commit()
    data=client.get('/api/v1/automation?project_id=project').json()
    row=data['tasks'][0]
    assert row['customer_id']=='cust' and row['project_id']=='project'
    assert row['phase']=='ready' and not row['remedies']
    assert not data['projects'][0]['can_manage']
    assert client.patch('/api/v1/projects/project/customers/cust',json={'git_branch':'master'}).status_code==403


def test_pending_assignment_is_rendered_with_current_details_without_number(routed, monkeypatch):
    db, manager, admin, alice, bob = routed
    draft = manager.create_task(dict(title='核对导出结果', project_id='project', owner_team_id='team',
                                    assignee_id=alice.id, priority='high', due_date='2026-12-20',
                                    description='按部门导出数据。\n与月报逐行核对。', deliverable='差异清单',
                                    acceptance_criteria='金额一致', require_file=True))
    task = act(manager, draft, 'publish')
    note = db.scalar(select(Notification))
    assert '按部门导出数据。\n与月报逐行核对。' in note.body
    note.subject = note.body = task['number']
    db.commit()
    sent = []
    monkeypatch.setattr(mail, 'send_message', lambda account, to, subject, body: sent.append((subject, body)))
    mail.process_outbox()
    [(subject, body)] = sent
    assert subject == '【任务发布】核对导出结果'
    assert task['number'] not in subject + body
    for text in ['按部门导出数据。\n与月报逐行核对。', '差异清单', '金额一致', '优先级：高', '2026-12-20', '上传附件']:
        assert text in body


def test_subscription_matches_the_task_to_the_device_credential(subscription):
    from task_center.devices import Device, timestamp
    client, factory, task, key = subscription
    with factory() as db:
        db.add(Device(id='worker',credential_id=key['id'],client='codex',name='worker',version='1',
                      capabilities=['execute'],key_hash='test',enabled=True,last_seen_at=timestamp()))
        db.commit()
    def current():
        return client.get('/api/v1/automation').json()['tasks'][0]['dispatch_device_ids']
    assert current() == ['worker']
    with factory() as db:
        db.get(AgentCredential,key['id']).task_types = ['document']
        db.commit()
    assert current() == []


def test_document_requires_upload_scope_but_no_git(subscription):
    client, factory, task, key = subscription
    with factory() as db:
        db.get(Project, 'project').git_url = None
        db.get(Task,task['id']).type = 'document'
        db.commit()
    assert client.get('/api/v1/automation').json()['tasks'][0]['gaps'] == ['单个凭证还需授权上传产出']
    with factory() as db:
        cred = db.get(AgentCredential,key['id'])
        cred.scopes = [*cred.scopes, 'files:write']
        db.commit()
    assert client.get('/api/v1/automation').json()['tasks'][0]['phase'] == 'ready'
