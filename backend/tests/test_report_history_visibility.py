"""历史列表与指定版本按当前阅读者授权，快照引用随原文同事务生效。"""
import pytest
from sqlalchemy import select, text

from test_api import api_ctx
from test_extended import ext_ctx
from test_stage_reports import _task
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations.daily_reporting import DailyScope
from task_center.integrations.stage_reporting import stage_history, stage_report
from task_center.models import Project, ProjectMember, ProjectTeam, TeamMember, User, WorkLog


@pytest.mark.parametrize('cadence', ['daily', 'weekly', 'monthly'])
@pytest.mark.parametrize('kind', ['personal', 'team'])
def test_history_and_pinned_snapshot_follow_reader_project_access(api_ctx, kind, cadence):
    client, login, factory, _ = api_ctx
    path = '/api/v1/reports/' + ('daily' if cadence == 'daily' else 'stage')
    scope = dict(team_id='team', report_type=kind)
    if kind == 'personal':
        scope['user_id'] = 'alice'
    if cadence != 'daily':
        scope['cadence'] = cadence

    def save(day, title):
        query = dict(scope, date=day)
        result = client.post(path + '/generate', json=query)
        assert result.status_code == 200 and title in result.text, result.text[:200]
        return dict(query, snapshot_id=result.json()['snapshot_id'])

    def history():
        result = client.get(path + '/history', params=scope)
        assert result.status_code == 200, result.text
        return [item['snapshot_id'] for item in result.json()]

    login('admin')
    with factory() as db:
        db.get(User, 'bob').role = 'manager'
        db.scalar(select(TeamMember).filter_by(user_id='bob')).role = 'manager'
        db.add(_task('common', '原项目任务', 'in_progress', created_at='2026-11-02T02:00:00Z'))
        db.commit()
    previous = save('2026-11-02', '原项目任务')
    with factory() as db:
        db.add(ProjectTeam(project_id='secret', team_id='team'))
        db.add_all(ProjectMember(user_id=uid, project_id='secret') for uid in ('alice', 'bob'))
        db.add(_task('sensitive', '新增项目任务', 'in_progress', project_id='secret',
                     created_at='2026-12-07T02:00:00Z'))
        db.commit()
    recent = save('2026-12-07', '新增项目任务')

    # 只变更代查主管的授权。报告创建人、执行人及原始内容均不变。
    login('bob')
    both = [recent['snapshot_id'], previous['snapshot_id']]
    assert history() == both
    assert '新增项目任务' in client.get(path, params=recent).text
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(project_id='secret', user_id='bob')))
        db.commit()
    if kind == 'team' and cadence == 'daily':
        # 团队日报入口本身要求管理所有当前关联项目。
        assert client.get(path + '/history', params=scope).status_code == 403
        assert client.get(path, params=previous).status_code == 403
    else:
        assert history() == [previous['snapshot_id']]
        older = client.get(path, params=previous)
        assert older.status_code == 200 and '原项目任务' in older.text
    denied = client.get(path, params=recent)
    assert denied.status_code in (403, 404) and '新增项目任务' not in denied.text
    if cadence != 'daily':
        assert client.get(path + '/export', params=recent).status_code in (403, 404)
    with factory() as db:
        db.add(ProjectMember(project_id='secret', user_id='bob'))
        db.commit()
    assert history() == both
    restored = client.get(path, params=recent)
    assert restored.status_code == 200 and '新增项目任务' in restored.text


def test_personal_daily_rechecks_task_assignment_within_the_same_project(ext_ctx):
    db, admin, alice, bob, *_ = ext_ctx
    day = '2026-12-07'
    task = _task('assigned', '当日新任务', created_at=day + 'T03:00:00Z')
    db.add(task)
    db.commit()
    personal = (db, principal_for_user(alice), 'team', 'personal', None)
    team = (db, principal_for_user(admin), 'team', 'team', None)
    sid = DailyScope(*personal).report(day, generate=True)['snapshot_id']
    tid = DailyScope(*team).report(day, generate=True)['snapshot_id']
    assert [s['snapshot_id'] for s in DailyScope(*personal).history()] == [sid]

    # 尚未实际参与过此任务。换人后原执行人仍在同一个项目，团队仍有权查看。
    task.assignee_id = bob.id
    db.commit()
    assert DailyScope(*personal).history() == []
    with pytest.raises(AppError) as denied:
        DailyScope(*personal).report(day, snapshot_id=sid)
    assert denied.value.status == 403
    assert [s['snapshot_id'] for s in DailyScope(*team).history()] == [tid]
    assert DailyScope(*team).report(day, snapshot_id=tid)['snapshot_id'] == tid


@pytest.mark.parametrize('kind,cadence', [('team', 'weekly'), ('personal', 'monthly')])
def test_sql_worklog_reference_change_and_rollback_affect_history_and_detail(ext_ctx, kind, cadence):
    db, admin, alice, *_ = ext_ctx
    admin.role = 'manager'
    db.add(Project(id='other', name='未授权项目'))
    db.add(_task('visible', '待处理事项', 'in_progress'))
    db.add(_task('outside', '其他项目事项', 'in_progress', project_id='other'))
    db.flush()
    db.add(WorkLog(task_id='visible', user_id=alice.id, work_date='2026-12-07', minutes=35))
    db.commit()
    scope = (db, principal_for_user(admin), 'team', kind, cadence, alice.id if kind == 'personal' else None)
    day = '2026-12-07'
    sid = stage_report(*scope, date=day, generate=True)['snapshot_id']
    # 模拟历史版本，验证已停用的工时引用仍参与旧快照授权检查。
    from task_center.integrations.records import ReportSnapshot
    old = db.get(ReportSnapshot, sid)
    old.data = dict(old.data, worklogs=[dict(id='legacy',task_id='visible',user_id=alice.id)])
    db.commit()

    def assert_visible():
        assert [r['snapshot_id'] for r in stage_history(*scope)] == [sid]
        assert stage_report(*scope, date=day, snapshot_id=sid)['snapshot_id'] == sid

    assert_visible()
    # 仅修改工时指向的任务，任务清单与项目范围不变。原事务内立即拒绝，回滚后恢复。
    change = db.execute(text("""
        UPDATE report_snapshots SET data = json_set(data, '$.worklogs[0].task_id', 'outside')
        WHERE id = :sid AND json_extract(data, '$.worklogs[0].task_id') = 'visible'
    """), {'sid': sid})
    assert change.rowcount == 1
    db.expire_all()
    assert stage_history(*scope) == []
    with pytest.raises(AppError) as denied:
        stage_report(*scope, date=day, snapshot_id=sid)
    assert denied.value.status == 403
    db.rollback()
    assert_visible()
