"""报告授权按当前请求批量复核。历史行与详情、导出引用同一组权限事实。"""
from copy import deepcopy

import pytest
from sqlalchemy import event, select

from test_extended import ext_ctx
from task_center import extended
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations.personal_reporting import check_personal_snapshot
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.reporting import check_export_authorization, export_authorization
from task_center.integrations.stage_reporting import _team_projects, stage_history
from task_center.models import File, Project, ProjectMember, ProjectTeam, Task, TaskFile, TeamMember


def seed_reports(db, admin, alice, *, cadence='weekly', personal=False, count=12, versions=5):
    admin.role = 'manager'
    team, start = 'team', '2026-12-07' if cadence == 'weekly' else '2026-12-01'
    subject = alice.id if personal else None
    tasks, work = [], []
    for i in range(count):
        task = Task(id=f't{i}', title='汇总日报', number=f'R-{i}', status='in_progress', project_id='project',
                    owner_team_id=team, created_by=admin.id, assignee_id=alice.id)
        db.add(task)
        db.add(File(id=f'f{i}', task_id=task.id, kind='output', shared=False, created_by=admin.id))
        tasks.append(dict(id=task.id, project_id='project', status='in_progress', title='汇总日报',
                          attachments=[dict(id=f'f{i}')]))
        work.append(dict(id=f'w{i}', task_id=task.id, user_id=alice.id, minutes=12, work_date='2026-12-08'))
    data = dict(tasks=tasks, worklogs=work, team_id=team, week_start=start, subject_user_name='甲',
                _team_project_ids=['project'], _project_ids=['project'])
    for version in range(1, versions + 1):
        key = f'{team}:{start}' if version == 1 else f'{team}:{start}:revision:{version}'
        db.add(ReportSnapshot(id=f'v{version}', team_id=team, subject_user_id=subject, snapshot_key=key,
                              cadence=cadence, revision=version, week_start=start, cutoff='2026-12-10',
                              data=deepcopy(data), created_by=admin.id))
    db.commit()
    db.expire_all()
    return principal_for_user(alice if personal else admin)


def measured(db, callback):
    statements = []

    def capture(conn, cursor, statement, params, context, many):
        statements.append(statement)

    event.listen(db.get_bind(), 'before_cursor_execute', capture)
    try:
        result = callback()
    finally:
        event.remove(db.get_bind(), 'before_cursor_execute', capture)
    return result, statements


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_history_checks_all_versions_in_one_batch_without_rendering(ext_ctx, monkeypatch, cadence, kind):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice, cadence=cadence, personal=kind == 'personal')
    monkeypatch.setattr(extended, 'enrich_weekly_report', lambda *_: pytest.fail('历史列表不展开正文'))
    load = lambda: stage_history(db, actor, 'team', kind, cadence)
    rows, statements = measured(db, load)
    assert [row['revision'] for row in rows] == [5, 4, 3, 2, 1]
    assert len(statements) <= 24
    assert all('files.text' not in sql and 'tasks.description' not in sql for sql in statements)
    changed = db.get(ReportSnapshot, 'v3')
    data = deepcopy(changed.data)
    data['tasks'][-1]['attachments'].append({'id': 'removed'})
    changed.data = data
    db.commit()
    assert [row['revision'] for row in load()] == [5, 4, 2, 1]
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id=actor.id)))
    db.commit()
    assert load() == []


def test_saved_weekly_rechecks_task_file_and_worklog_without_per_task_sql(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice)
    load = lambda: extended.weekly_snapshot(db, actor, 'team', '2026-12-07')
    result, statements = measured(db, load)
    assert result['revision'] == 5 and len(statements) <= 20
    snapshot = db.get(ReportSnapshot, 'v5')
    fingerprint, statements = measured(db, lambda: export_authorization(db, actor, snapshot.data))
    assert len(statements) <= 14
    assert fingerprint['tasks']['t0'] == dict(project_role='manager', team_role='manager', manages=True,
                                               assignee=False, acceptor=False, collaborator=False)
    assert fingerprint['files']['f0'] and fingerprint['worklogs']['w0'] == dict(project_id='project', own=False)
    data = deepcopy(snapshot.data)
    data['worklogs'][-1]['task_id'] = 'unavailable'
    snapshot.data = data
    db.commit()
    with pytest.raises(AppError) as denied:
        load()
    assert denied.value.code == 'FORBIDDEN'
    data = deepcopy(data)
    data['tasks'][0]['id'] = 'removed'
    snapshot.data = data
    db.commit()
    with pytest.raises(AppError) as denied:
        load()
    assert denied.value.code == 'NOT_FOUND'


def test_explicit_weekly_version_loads_only_the_requested_document(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice)
    result, statements = measured(
        db, lambda: extended.weekly_snapshot(db, actor, 'team', '2026-12-07', snapshot_id='v2'))
    assert result['revision'] == 2
    assert sum('report_snapshots.data' in sql for sql in statements) == 1


def test_personal_authorization_rechecks_every_shared_file_context_and_does_not_cache_revocation(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice, personal=True)
    row = db.get(ReportSnapshot, 'v1')
    source = db.get(File, 'f0')
    source.kind = 'source'
    link = TaskFile(task_id='t1', file_id='f0', shared=True)
    db.add(link)
    db.commit()
    _, statements = measured(db, lambda: check_personal_snapshot(db, actor, row))
    assert len(statements) <= 18
    assert len(stage_history(db, actor, 'team', 'personal', 'weekly')) == 5
    link.shared = False
    db.commit()
    with pytest.raises(AppError) as denied:
        check_personal_snapshot(db, actor, row)
    assert denied.value.code == 'SNAPSHOT_SCOPE_CHANGED' and '附件' in denied.value.message
    assert stage_history(db, actor, 'team', 'personal', 'weekly') == []


def test_export_rejects_changed_membership_even_when_all_tasks_are_still_visible(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice)
    report = deepcopy(db.get(ReportSnapshot, 'v1').data)
    report['_authorization'] = export_authorization(db, actor, report)
    db.scalar(select(TeamMember).filter_by(user_id=admin.id)).role = 'member'
    db.commit()
    with pytest.raises(AppError) as denied:
        check_export_authorization(db, actor, report)
    assert denied.value.code == 'EXPORT_SCOPE_CHANGED'
    assert len(extended.weekly_history('team', db, actor)) == 5


def test_team_project_checks_include_paused_and_refuse_missing_membership_in_batches(ext_ctx):
    db, admin, *_ = ext_ctx
    admin.role = 'manager'
    actor = principal_for_user(admin)
    for index in range(15):
        pid = f'project-{index}'
        db.add(Project(id=pid, name=pid, status='paused' if index == 0 else 'active'))
        db.add(ProjectTeam(team_id='team', project_id=pid))
        db.add(ProjectMember(user_id=admin.id, project_id=pid, role='member'))
    db.commit()
    result, statements = measured(db, lambda: extended.require_complete_team_scope(db, actor, 'team'))
    assert len(result) == 16 and 'project-0' in result and len(statements) <= 8
    db.delete(db.scalar(select(ProjectMember).filter_by(user_id=admin.id, project_id='project-0')))
    db.commit()
    (permitted, complete), statements = measured(db, lambda: _team_projects(db, actor, 'team'))
    assert len(permitted) == 15 and not complete and len(statements) <= 8
    with pytest.raises(AppError) as denied:
        extended.require_complete_team_scope(db, actor, 'team')
    assert denied.value.code == 'SNAPSHOT_SCOPE_INCOMPLETE'


def test_legacy_weekly_history_requires_captured_project_even_with_no_current_tasks(ext_ctx):
    db, admin, alice, *_ = ext_ctx
    actor = seed_reports(db, admin, alice)
    row = db.get(ReportSnapshot, 'v3')
    data = deepcopy(row.data)
    data.pop('_team_project_ids')
    data['by_project'] = [{'project_id': 'no-longer-visible'}]
    row.data = data
    db.commit()
    assert [r['revision'] for r in extended.weekly_history('team', db, actor)] == [5, 4, 2, 1]
    with pytest.raises(AppError) as denied:
        extended.weekly_snapshot(db, actor, 'team', '2026-12-07', snapshot_id=row.id)
    assert denied.value.code == 'SNAPSHOT_SCOPE_CHANGED'
    assert denied.value.details['reason_code'] == 'SNAPSHOT_SCOPE_INCOMPLETE'


def test_admin_source_requires_explicit_project_membership_and_rechecks_another_session(ext_ctx):
    db, admin, alice, _, factory, _ = ext_ctx
    seed_reports(db, admin, alice)
    admin.role = 'admin'
    actor = principal_for_user(admin)
    source = db.get(File, 'f0')
    source.kind = 'source'
    db.commit()
    assert len(extended.weekly_history('team', db, actor)) == 5
    with factory() as worker:
        worker.delete(worker.scalar(select(ProjectMember).filter_by(user_id=admin.id)))
        worker.commit()
    assert extended.weekly_history('team', db, actor) == []
    with pytest.raises(AppError) as denied:
        extended.weekly_snapshot(db, actor, 'team', '2026-12-07')
    assert denied.value.details['scope_kind'] == 'attachment'
    with factory() as worker:
        worker.get(File, source.id).kind = 'output'
        worker.commit()
    assert len(extended.weekly_history('team', db, actor)) == 5
