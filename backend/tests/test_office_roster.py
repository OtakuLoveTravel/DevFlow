from task_center.core.security import principal_for_user
from task_center.models import ProjectMember, Team, TeamMember, User
from task_center.office_api import office_snapshot
from task_center.offboarding import confirm_offboarding, preview_offboarding
from task_center.services import TaskService
from test_extended import ext_ctx, ext_draft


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


def test_offboarding_keeps_handoff_name_but_not_a_live_desk(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    actor = principal_for_user(admin)
    draft = ext_draft(db, admin)
    TaskService(db, actor).action(draft['id'], 'publish', {'expected_version': draft['version']})
    plan = preview_offboarding(db, actor, alice.id)
    result = confirm_offboarding(db, actor, alice.id, 'transfer', plan['preview_version'], {draft['id']: bob.id})
    assert result['status'] == 'complete'
    for viewer in (bob, admin):
        for project in (None, 'project'):
            snapshot = office_snapshot(project, None, principal_for_user(viewer), db)
            desks = {d['id']: d for d in snapshot['desks']}
            assert set(desks) == {'admin', 'bob'}
            assert desks['bob']['queue'][0]['id'] == draft['id']
            assert snapshot['handoffs'][0]['to_id'] == alice.id
            assert snapshot['history_people'] == [{'id': alice.id, 'name': alice.name}]
    # 可见任务撤权后，其原执行人的姓名也要同时消失。
    db.query(ProjectMember).filter_by(user_id=bob.id).delete()
    db.commit()
    snapshot = office_snapshot(None, None, principal_for_user(bob), db)
    assert not snapshot['nodes'] and not snapshot['handoffs'] and not snapshot['history_people']


def test_disabled_account_with_open_work_and_ungrouped_active_member(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    draft = ext_draft(db, admin)
    manager = principal_for_user(admin)
    TaskService(db, manager).action(draft['id'], 'publish', {'expected_version': draft['version']})
    alice.active = False
    db.query(TeamMember).filter_by(user_id=bob.id).delete()
    db.commit()
    desk = roster(db, bob, 'project')
    assert set(desk) == {'admin', 'bob'}
    assert desk['bob']['profile']['teams'] == []
    for task_id in (None, draft['id']):
        snapshot = office_snapshot('project', task_id, manager, db)
        assert alice.id not in {d['id'] for d in snapshot['desks']}
        assert snapshot['nodes'][0]['assignee_id'] == alice.id
        assert snapshot['history_people'] == [{'id': alice.id, 'name': alice.name}]
        if task_id:
            assert [d['id'] for d in snapshot['desks']] == [admin.id]
            assert 'profile' not in snapshot['desks'][0]
    alice.active = True
    db.commit()
    assert roster(db, bob)['alice']['profile']['active']


def test_disabled_idle_project_member_never_becomes_a_history_participant(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    alice.active = False
    bob.available = False
    db.commit()
    snapshot = office_snapshot('project', None, principal_for_user(admin), db)
    assert {d['id'] for d in snapshot['desks']} == {'admin', 'bob'}
    assert not snapshot['history_people']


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
