from task_center.core.security import principal_for_user
from task_center.models import Team, TeamMember, User
from task_center.office_api import office_snapshot
from test_extended import ext_ctx


def roster(db, user, project=None):
    data = office_snapshot(project, None, principal_for_user(user), db)
    return {row['id']: row for row in data['desks']}


def test_real_accounts_cross_team_roles_and_changes(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    db.add(Team(id='other', name='测试', manager_id=alice.id))
    db.flush()
    db.add(TeamMember(team_id='other', user_id=alice.id, role='member'))
    db.commit()
    first = roster(db, admin)
    assert len(first) == 3
    assert {t['name']: t['role'] for t in first['alice']['profile']['teams']} == {'研发':'member', '测试':'manager'}
    db.get(Team, 'other').manager_id = bob.id
    alice.role = 'manager'
    db.commit()
    second = roster(db, admin)
    assert second['alice']['profile']['role'] == 'manager'
    assert all(team['role']=='member' for team in second['alice']['profile']['teams'])
    assert any(team['role']=='manager' for team in second['bob']['profile']['teams'])


def test_hundred_accounts_scope_and_idle_members(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    db.add_all(User(id=f'u{i}', name='同名', email=f'u{i}@example.local', password_hash='x') for i in range(97))
    db.commit()
    assert len(roster(db, admin)) == 100
    assert len(roster(db, admin, 'project')) == 3
    assert set(roster(db, alice)) == {'alice','admin','bob'}
    db.get(User, 'u1').active = False
    db.commit()
    assert len(roster(db, admin)) == 99


def test_seating_reads_only_explicit_positions(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    admin.responsibilities = '负责协调总经理办公室'
    alice.responsibilities = '职务：总经理\n内部备注'
    bob.responsibilities = 'Job title: Manager'
    db.commit()
    rows = roster(db, admin)
    assert 'position' not in rows['admin']['profile']
    assert rows['alice']['profile']['position'] == 'general'
    assert rows['bob']['profile']['position'] == 'manager'
    assert '内部备注' not in str(rows)
    alice.responsibilities = '职务：老板'
    db.commit()
    assert roster(db, admin)['alice']['profile']['position'] == 'owner'
