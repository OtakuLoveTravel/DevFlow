"""区间裁剪与统计复用不能改变全局分摊或他人工时的授权边界。"""
from fractions import Fraction

import pytest
from sqlalchemy import event

from task_center import effort
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.dashboard_analysis import team_workload
from task_center.models import Project, Task, Team, WorkLog
from test_extended import ext_ctx


@pytest.mark.parametrize('minutes', [(480,), (480,) * 7, (240, 160, 137, 0), (0, 0)])
@pytest.mark.parametrize('used', [0, 1, 77, 480, 600])
def test_whole_minutes_match_largest_remainder(minutes, used):
    entries = [dict(id=str(i), raw=value) for i, value in enumerate(minutes)]
    budget = max(0, max(minutes) - used)
    exact = {row['id']: Fraction(row['raw'] * budget, sum(minutes) or 1) for row in entries}
    expected = effort._rounded_allocation(exact)
    assert effort._daily_minutes(entries, used) == expected
    assert effort._daily_minutes(entries[::-1], used) == expected
    assert sum(expected.values()) == budget


def overlapping_tasks(db):
    db.add(Project(id='outside', name='其他项目'))
    db.flush()
    for key, project in [('a', 'project'), ('b', 'outside')]:
        task = Task(id=key, title='跨年工作', number=key, project_id=project, owner_team_id='team',
                    assignee_id='alice', created_by='admin', status='accepted', start_date='2026-12-30',
                    due_date='2027-01-02', completed_at='2027-01-02', fields={'text': '合成内容' * 1000})
        db.add(task)
        db.flush()
        effort.refresh_task(db, task)
    db.commit()


def test_period_plans_keep_global_shares_original_dates_and_refresh_on_pause(ext_ctx):
    db, *_ = ext_ctx
    overlapping_tasks(db)
    period = dict(start='2026-12-31', end='2027-01-02')
    full = effort.planned_worklogs(db, ['a', 'b'])
    sliced = effort.planned_worklogs(db, ['a'], **period)
    assert [vars(row) for row in sliced] == [
        vars(row) for row in full if row.task_id == 'a' and period['start'] <= row.work_date < period['end']
    ]
    assert [row.minutes for row in sliced] == [240, 240]
    assert len(effort.planned_worklogs(db, ['a'])) == 4
    db.get(Project, 'outside').status = 'paused'
    db.commit()
    assert [row.minutes for row in effort.planned_worklogs(db, ['a'], **period)] == [480, 480]
    assert sum(row.minutes for row in effort.effective_worklogs(db, ['a'])) == 4 * 480


def test_mixed_fractional_intervals_keep_precision_without_loading_task_content(ext_ctx):
    db, *_ = ext_ctx
    overlapping_tasks(db)
    db.add(Task(id='c', title='手工记录', number='c', project_id='project', owner_team_id='team',
                created_by='admin', assignee_id='alice', status='in_progress'))
    db.flush()
    db.add_all([
        WorkLog(id='precise', task_id='c', user_id='alice', work_date='2026-12-31', minutes=2,
                started_at='2026-12-31T10:00:00+08:00', ended_at='2026-12-31T10:01:30+08:00'),
        WorkLog(id='legacy', task_id='c', user_id='alice', work_date='2026-12-31', minutes=10),
    ])
    db.commit()
    statements = []

    def collect(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(db.bind, 'before_cursor_execute', collect)
    try:
        rows = effort.effective_worklogs(db, ['a', 'b', 'c'])
    finally:
        event.remove(db.bind, 'before_cursor_execute', collect)
    assert not any('tasks.fields' in sql or 'tasks.description' in sql for sql in statements)
    day = {row.id: row.minutes for row in rows if row.work_date == '2026-12-31'}
    assert day == {'precise': 2, 'legacy': 10, 'date:a:alice:2026-12-31': 234, 'date:b:alice:2026-12-31': 234}


def test_workload_allocates_once_and_limits_other_people_to_managed_tasks(ext_ctx, monkeypatch):
    db, admin, alice, *_ = ext_ctx
    overlapping_tasks(db)
    # 团队负责人可进团队负荷，但未取得该项目或任务的管理权。
    db.get(Team, 'team').manager_id = alice.id
    db.add(WorkLog(task_id='a', user_id='bob', work_date='2026-12-31', minutes=37, note='他人私有工时'))
    db.commit()
    calculate = effort.effective_worklogs
    calls = []

    def count(session, ids):
        calls.append(set(ids))
        return calculate(session, ids)

    monkeypatch.setattr(effort, 'effective_worklogs', count)
    args = dict(team_id='team', start='2026-12-31', end='2027-01-01', project_id='project', db=db)
    own = dict(user_id='alice', actual_minutes=240, planned_minutes=240)
    assert team_workload(**args, actor=principal_for_user(alice)) == {'by_member': [own]}
    assert calls == [{'a'}]
    assert team_workload(**args, actor=principal_for_user(admin)) == {
        'by_member': [own, dict(user_id='bob', actual_minutes=37, planned_minutes=0)]
    }
    assert calls == [{'a'}, {'a'}]
    args['project_id'] = 'outside'
    with pytest.raises(AppError) as exc:
        team_workload(**args, actor=principal_for_user(alice))
    assert exc.value.status == 403
