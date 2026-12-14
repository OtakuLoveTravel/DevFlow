"""团队与项目授权、发件人选择和项目状态的 HTTP 回归。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import event, select

from test_api import api_ctx, make_task
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.integrations.records import MailAccount
from task_center.models import AuditEvent, Project, ProjectMember, Task, Team, TeamMember, User

BASE = '/api/v1/'
PROJECT = BASE + 'projects/project'
TEAM = BASE + 'teams/team'
SENDERS = BASE + 'organization/mail-senders'


def sender(ident, **options):
    data = dict(id=ident, owner_id='admin', email=ident + '@example.org', name='private',
                secret_env='PRIVATE_IDENTIFIER', smtp_host='smtp.qq.com', team_ids=['team'],
                status='active', verified_at='2026-12-01', last_error='DO-NOT-LEAK')
    return MailAccount(**{**data, **options})


@pytest.fixture
def org(api_ctx):
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.get(User, 'bob').active = False
        db.add(User(id='viewer', name='只读成员', password_hash=db.get(User, 'alice').password_hash,
                    role='viewer', email='viewer@example.local'))
        db.add(Team(id='other', name='其他团队', manager_id='admin'))
        db.scalar(select(TeamMember).filter_by(user_id='admin')).role = 'manager'
        db.add_all([
            sender('good'), sender('disabled', status='disabled'), sender('missing', owner_id='deleted'),
            sender('other', team_ids=['other']), sender('both', team_ids=['team', 'other']),
            sender('pending', verified_at=None), sender('unauthorized', owner_id='alice'),
            sender('unapproved', smtp_host='blocked.example.org'),
            sender('personal', owner_id='bob', secret_env='', encrypted_secret='opaque'),
            sender('empty', team_ids=[]), sender('bad', team_ids=None),
        ])
        db.commit()
    login('admin')
    return client, login, factory


def rows(**values):
    return [dict(user_id=uid, role=role) for uid, role in values.items()]


ORIGINAL = rows(admin='manager', alice='member', bob='member')


def replace(client, url, members, expected=ORIGINAL):
    return client.put(url + '/members', json=dict(members=members, expected_members=expected))


def members(client, url):
    path, ident = url.rsplit('/', 1)
    row = next(item for item in client.get(path).json() if item['id'] == ident)
    return {m['user_id']: m['role'] for m in row['members']}


def test_sender_fields_and_management_scope(org):
    client, login, factory = org
    data = client.get(SENDERS)
    assert data.status_code == 200, data.text
    assert {r['id'] for r in data.json()} == {'good', 'other', 'both', 'personal'}
    assert all(set(r) == {'id', 'owner_id', 'owner_name', 'email', 'team_ids'} for r in data.json())
    assert all(value not in data.text for value in ('PRIVATE_IDENTIFIER', 'opaque', 'DO-NOT-LEAK'))
    login('alice')
    assert client.get(SENDERS).status_code == 403
    with factory() as db:
        db.scalar(select(ProjectMember).filter_by(user_id='alice')).role = 'manager'
        db.commit()
    data = client.get(SENDERS)
    assert {r['id'] for r in data.json()} == {'good', 'both', 'personal'}
    assert all(r['team_ids'] == ['team'] for r in data.json())
    assert client.patch(TEAM, json={'default_mail_account_id': 'good'}).status_code == 403
    assert client.patch(PROJECT, json={'mail_account_id': 'good'}).status_code == 200
    assert client.patch(PROJECT, json={'mail_account_id': 'other'}).status_code == 400


def test_sender_authorization_is_checked_again_after_selection(org):
    client, login, factory = org
    assert client.patch(PROJECT, json={'manager_ids': ['alice']}).status_code == 200
    login('alice')
    assert 'good' in [r['id'] for r in client.get(SENDERS).json()]
    path = BASE + 'projects'
    data = {'name': '尚未关联团队', 'mail_account_id': 'other'}
    assert client.post(path, json=data).status_code == 400
    data['mail_account_id'] = 'good'
    created = client.post(path, json=data)
    assert created.status_code == 200 and created.json()['mail_account_id'] == 'good'
    with factory() as db:
        db.get(MailAccount, 'good').team_ids = ['other']
        db.commit()
    assert client.patch(PROJECT, json={'mail_account_id': 'good'}).status_code == 400
    url = path + '/' + created.json()['id'] + '/teams'
    assert client.post(url, json={'team_id': 'team'}).status_code == 400


def test_sender_list_loads_owners_and_host_policy_in_batches(org):
    client, _, factory = org
    with factory() as db:
        for i in range(50):
            db.add(User(id=str(i), name='成员', role='member', password_hash='-'))
            db.add(sender(str(i), owner_id=str(i), secret_env='', encrypted_secret='synthetic'))
        db.commit()
        engine = db.get_bind()
    queries = []

    def count_queries(conn, cursor, statement, *args):
        queries.append(statement)

    event.listen(engine, 'before_cursor_execute', count_queries)
    try:
        result = client.get(SENDERS)
        assert result.status_code == 200 and len(result.json()) == 54
        assert len(queries) <= 9
    finally:
        event.remove(engine, 'before_cursor_execute', count_queries)


@pytest.mark.parametrize('url,model,key', [
    (TEAM, Team, 'default_mail_account_id'), (PROJECT, Project, 'mail_account_id'),
])
def test_sender_validation_and_unavailable_historical_value(org, url, model, key):
    client, _, factory = org
    assert client.patch(url, json={key: 'good'}).json()[key] == 'good'
    for bad in ['disabled', 'other', 'missing', 'unauthorized', 'pending', 'unapproved', 'bad', 'unknown', {}, False]:
        result = client.patch(url, json={key: bad, 'name': '不得写入'})
        assert result.status_code == 400, result.text
    assert client.patch(url, json={key: None}).json()[key] is None
    with factory() as db:
        row = db.get(model, url.rsplit('/', 1)[1])
        assert row.name != '不得写入'
        setattr(row, key, 'gone')
        db.commit()
    assert client.patch(url, json={'name': '改名'}).json()[key] == 'gone'
    assert client.patch(url, json={'name': '继续改名', key: 'gone'}).json()[key] == 'gone'
    assert client.patch(url, json={key: ''}).json()[key] is None


def test_create_project_and_add_teams_recheck_sender(org):
    client, _, factory = org
    create = BASE + 'projects'
    data = dict(name='暂停项目', status='paused', team_ids=['team'], mail_account_id='good')
    project = client.post(create, json=data).json()
    assert project['status'] == 'paused' and project['mail_account_id'] == 'good'
    project = client.post(create, json={'name': '先配置发件人', 'mail_account_id': 'good'}).json()
    assert project['mail_account_id'] == 'good'
    url = create + '/' + project['id']
    assert client.post(url + '/teams', json={'team_id': 'team'}).status_code == 200
    assert client.post(url + '/teams', json={'team_id': 'other'}).status_code == 400
    assert client.patch(url, json={'mail_account_id': 'both'}).status_code == 200
    assert client.post(url + '/teams', json={'team_id': 'other'}).status_code == 200
    assert client.patch(url, json={'mail_account_id': 'good'}).status_code == 400
    for bad in [{'team_ids': ['team', 'other'], 'mail_account_id': 'good'}, {'team_ids': ['team', 'team']},
                {'status': 'unknown'}, {'manager_ids': ['viewer']}, {'team_ids': [{}]}]:
        assert client.post(create, json={'name': '不可留下', **bad}).status_code == 400
    team = dict(name='新建团队', default_mail_account_id='good')
    assert client.post(BASE + 'teams', json=team).status_code == 400
    with factory() as db:
        assert db.scalar(select(Project.id).filter_by(name='不可留下')) is None
        assert db.scalar(select(Team.id).filter_by(name='新建团队')) is None


def test_mail_settings_use_the_same_route_validation(org):
    client, _, _ = org
    path = BASE + 'mail-accounts/'
    data = dict(set_default_team_id='team', project_id='project')
    for account in ['pending', 'disabled', 'other', 'unapproved']:
        assert client.patch(path + account, json=data).status_code == 400
    assert client.patch(path + 'unauthorized', json=data).status_code == 404
    assert client.patch(path + 'good', json=data).status_code == 200
    assert client.patch(PROJECT, json={'mail_account_id': 'both'}).status_code == 200
    assert client.post(PROJECT + '/teams', json={'team_id': 'other'}).status_code == 200
    assert client.patch(path + 'good', json={'project_id': 'project'}).status_code == 400
    assert client.patch(path + 'both', json={'project_id': 'project'}).status_code == 200


def test_project_team_invitation_cannot_expand_sender_scope_by_guessing_ids(org):
    client, login, _ = org
    assert client.patch(PROJECT, json={'manager_ids': ['alice']}).status_code == 200
    login('alice')
    for tid in ('other', 'gone'):
        result = client.post(PROJECT + '/teams', json={'team_id': tid})
        assert result.status_code == 400 and result.json()['message'] == '团队不存在或不可见'
    assert all('other' not in row['team_ids'] for row in client.get(SENDERS).json())
    login('admin')
    assert client.post(BASE + 'teams/other/members', json={'user_id': 'alice'}).status_code == 200
    login('alice')
    assert client.post(PROJECT + '/teams', json={'team_id': 'other'}).status_code == 200
    assert any('other' in row['team_ids'] for row in client.get(SENDERS).json())


@pytest.mark.parametrize('url', [PROJECT, TEAM])
def test_batch_add_remove_change_and_conflict(org, url):
    client, _, factory = org
    desired = rows(admin='manager', bob='manager', viewer='member')
    result = replace(client, url, desired, list(reversed(ORIGINAL)))
    assert result.status_code == 200 and sorted(result.json()['manager_ids']) == ['admin', 'bob']
    assert members(client, url) == {'admin': 'manager', 'bob': 'manager', 'viewer': 'member'}
    assert replace(client, url, ORIGINAL).status_code == 409
    assert replace(client, url, desired, desired).status_code == 200
    with factory() as db:
        actions = db.scalars(select(AuditEvent).filter_by(actor_id='admin')).all()
        assert len(actions) == 3
        assert any(a.action.endswith('member.remove') and a.details['user_id'] == 'alice' for a in actions)
    assert replace(client, url, rows(admin='manager', viewer='manager'), desired).status_code == 400
    assert replace(client, url, ORIGINAL, desired).status_code == 200


@pytest.mark.parametrize('url', [PROJECT, TEAM])
def test_invalid_batch_does_not_partially_grant_or_audit(org, url):
    client, login, factory = org
    invalid = [[], None, ['admin'], [{}], ORIGINAL + ORIGINAL, rows(admin='member'),
               rows(admin='manager', bob='bad'), rows(admin='manager', alice='manager', bad='member'),
               rows(admin='manager', viewer='manager')]
    for values in invalid:
        result = replace(client, url, values)
        assert result.status_code == 400, result.text
    assert client.put(url + '/members', json={'members': ORIGINAL}).status_code == 400
    assert members(client, url) == {'admin': 'manager', 'alice': 'member', 'bob': 'member'}
    with factory() as db:
        assert db.scalar(select(AuditEvent)) is None
    assert client.post(url + '/members', json={'user_id': 'viewer', 'role': 'manager'}).status_code == 400
    assert client.post(url + '/members', json={'user_id': 'bob', 'role': 'manager'}).status_code == 200
    login('alice')
    assert replace(client, url, ORIGINAL).status_code == 403
    assert client.patch(url, json={'name': '越权'}).status_code == 403


@pytest.mark.parametrize('url', [PROJECT, TEAM])
def test_only_one_simultaneous_batch_can_replace_the_same_member_list(org, url):
    client, _, _ = org
    barrier = Barrier(2)

    def change(uid):
        barrier.wait()
        return replace(client, url, rows(admin='manager', **{uid: 'manager'})).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(change, ['alice', 'bob'])) == [200, 409]
    assert len(members(client, url)) == 2


def test_legacy_team_single_edits_preserve_primary_and_batch_can_repair_role(api_ctx):
    client, login, _, _ = api_ctx
    login('admin')
    # 历史数据只设置了 Team.manager_id，成员表中该主管的角色仍为 member。
    assert client.post(TEAM + '/members', json={'user_id': 'bob', 'role': 'manager'}).status_code == 200
    assert client.delete(TEAM + '/members/alice').status_code == 200
    assert client.delete(TEAM + '/members/admin').status_code == 400
    assert client.post(TEAM + '/members', json={'user_id': 'admin', 'role': 'member'}).status_code == 400
    expected = rows(admin='member', bob='manager')
    assert replace(client, TEAM, rows(admin='manager', alice='member'), expected).status_code == 200
    assert members(client, TEAM) == {'admin': 'manager', 'alice': 'member'}


def test_manager_guards_survive_login_disable_and_viewer_role_change(org):
    client, login, factory = org
    assert replace(client, TEAM, rows(admin='member', bob='manager')).status_code == 400
    assert replace(client, PROJECT, rows(bob='manager')).status_code == 400
    assert client.patch(PROJECT, json={'manager_ids': ['bob']}).status_code == 200
    assert client.post(PROJECT + '/members', json={'user_id': 'bob', 'role': 'member'}).status_code == 400
    assert client.patch(PROJECT, json={'manager_ids': ['viewer']}).status_code == 400
    assert client.patch(PROJECT, json={'manager_ids': ['bob', 'alice']}).status_code == 200
    assert client.delete(PROJECT + '/members/alice').status_code == 200
    with factory() as db:
        db.add(TeamMember(team_id='team', user_id='viewer', role='manager'))
        db.add(ProjectMember(project_id='project', user_id='viewer', role='manager'))
        db.commit()
    assert client.patch(PROJECT, json={'manager_ids': ['bob', 'viewer']}).status_code == 200
    assert client.delete(PROJECT + '/members/bob').status_code == 400
    login('viewer')
    assert client.get(SENDERS).status_code == 403
    for url in (TEAM, PROJECT):
        assert client.patch(url, json={'name': '越权'}).status_code == 403
        assert client.post(url + '/members', json={'user_id': 'bob'}).status_code == 403
        assert client.delete(url + '/members/bob').status_code == 403
        assert replace(client, url, ORIGINAL).status_code == 403
    assert client.post(BASE + 'projects', json={'name': '越权'}).status_code == 403
    assert client.post(PROJECT + '/teams', json={'team_id': 'other'}).status_code == 403


def test_removing_members_and_pausing_project_invalidate_related_leases(org):
    client, _, factory = org
    ids = [make_task(client)['id'] for _ in range(2)]
    with factory() as db:
        for tid, uid in zip(ids, ('alice', 'bob')):
            db.add(AgentCredential(id=uid, name=uid, user_id=uid, created_by='admin', token_hash=uid,
                                   project_ids=['project'], scopes=['tasks:read'], task_types=[], source_file_ids=[]))
            db.flush()
            db.add(TaskLease(id=uid, task_id=tid, credential_id=uid, assignee_id=uid, expires_at='2099-12-31'))
        db.commit()
    assert replace(client, PROJECT, rows(admin='manager', bob='member')).status_code == 200
    with factory() as db:
        assert db.get(TaskLease, 'alice').active is False
        assert db.get(TaskLease, 'bob').active is True
    before = client.patch(PROJECT, json={'mail_account_id': 'good', 'description': '项目介绍'}).json()
    assert client.patch(PROJECT, json={'status': 'invalid'}).status_code == 400
    for status in ('paused', 'active'):
        result = client.patch(PROJECT, json={'status': status})
        assert result.status_code == 200 and result.json() == {**before, 'status': status}
        with factory() as db:
            assert db.get(TaskLease, 'bob').active is False
            assert all(db.get(Task, tid).status == 'draft' for tid in ids)
