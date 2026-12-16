from datetime import date
from uuid import uuid4

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.devices import timestamp
from task_center.entrypoints.mcp.service import dispatch
from task_center.execution_records import StepEvent
from task_center.integrations.project_risks import risks
from task_center.models import Task, TaskEvent
from task_center.services import TaskService
from task_center.team_flow import build_team_flow
from test_feature04 import ctx, ext_ctx
from test_handoff import active, read_tool
from test_mcp import mcp_db, published_task
from test_orchestration import act, invoke


def test_accepted_execution_requests_rejected_but_rework_allowed(mcp_db):
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        for action in ('start', 'submit', 'accept'):
            actor = mcp_db['admin' if action == 'accept' else 'alice']
            task = TaskService(db, actor).action(task['id'], action, dict(
                expected_version=task['version'], summary='已验证'))
    for action in ('remind', 'materials', 'stop', 'takeover', 'retry'):
        with pytest.raises(AppError) as exc:
            invoke(mcp_db, task, action=action, reason='核对结果', request_id=str(uuid4()))
        assert exc.value.code == 'INVALID_TRANSITION'
    act(mcp_db, task, action='return_accepted', reason='补充测试')
    with mcp_db['factory']() as db:
        assert db.get(Task, task['id']).status == 'in_progress'


def test_stale_session_is_a_signal_not_a_change(mcp_db, active):
    ident, token = active['task_id'], mcp_db['token']
    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    dispatch(token, 'report_step_event', dict(**active, **binding, kind='running', step_id='test',
             summary='执行测试', occurred_at=timestamp(), request_id='workflow-test'))
    with mcp_db['factory']() as db:
        assert ident not in build_team_flow(db, mcp_db['admin'])['decisions']
        db.scalars(select(StepEvent)).one().occurred_at = timestamp(-91)
        db.commit()
        result = build_team_flow(db, mcp_db['admin'])
        assert ident in result['decisions']
        row = next(n for n in result['nodes'] if n['id'] == ident)
        assert row['can_coordinate'] and not row['blocked']
        assert db.get(Task, ident).version == active['expected_version']


def test_review_backlog_before_acceptance_and_replanning(ctx):
    db, admin, _ = ctx
    task = db.get(Task, 't')
    task.status = 'accepted'
    task.accepted_at = task.completed_at = '2026-12-13T16:00:00Z'
    task.due_date = '2026-12-30'
    for action, at, data in [
        ('submit', '2026-12-11T03:00:00Z', {}),
        ('reschedule', '2026-12-13T16:00:00Z', {'old_plan': {'due_date': '2026-12-10'}}),
        ('accept', task.accepted_at, {})
    ]:
        db.add(TaskEvent(task_id='t', actor_id='admin', action=action, details=data, created_at=at))
    db.commit()
    result = risks(db, admin, 'project', date(2026, 12, 13))
    assert {r['rule'] for r in result['items']} == {'overdue', 'backlog'}
    assert not result['accepted']
    assert task.status == 'accepted' and task.due_date == '2026-12-30'
    assert not risks(db, admin, 'project', date(2026, 12, 14))['items']


def test_future_blocker_and_publication_do_not_leak(ctx):
    db, admin, _ = ctx
    task = db.get(Task, 't')
    task.blocked_reason = '未来才录入的原因'
    db.add(TaskEvent(task_id='t', actor_id='admin', action='progress', created_at='2026-12-12T00:00:00Z'))
    db.commit()
    result = risks(db, admin, 'project', date(2026, 12, 11))
    assert '未来才录入' not in str(result)
    db.add(TaskEvent(task_id='t', actor_id='admin', action='publish', created_at='2026-12-11T00:00:00Z'))
    db.commit()
    assert not risks(db, admin, 'project', date(2026, 12, 10))['tasks']


def test_incomplete_history_is_not_marked_late(ctx):
    db, admin, _ = ctx
    task = db.get(Task, 't')
    task.status = 'accepted'
    task.accepted_at = '2026-12-13T16:00:00Z'
    db.commit()
    result = risks(db, admin, 'project', date(2026, 12, 13))
    assert result['unknown'] == ['t'] and not result['items']
    assert result['metrics']['on_time']['total'] == 0


def test_rework_after_cutoff_keeps_original_acceptance(ctx):
    db, admin, _ = ctx
    task = db.get(Task, 't')
    task.status, task.progress = 'in_progress', 90
    accepted_at = '2026-12-10T07:00:00Z'
    db.add_all([
        TaskEvent(task_id='t', actor_id='admin', action='accept', created_at=accepted_at),
        TaskEvent(task_id='t', actor_id='admin', action='return_accepted',
                  details={'previous_accepted_at': accepted_at}, created_at='2026-12-10T16:00:00Z')
    ])
    db.commit()
    before = risks(db, admin, 'project', date(2026, 12, 10))
    assert before['day_complete'] == ['t'] and not before['items']
    after = risks(db, admin, 'project', date(2026, 12, 11))
    assert after['accepted'] == 0 and any(r['rule'] == 'overdue' for r in after['items'])


def test_preview_preserves_rule_zone(mcp_db):
    from datetime import datetime, UTC
    from task_center.workflow_rules import RuleInput, preview
    with mcp_db['factory']() as db:
        spec = RuleInput(project_id='p1', team_id='team1', title='草稿', action='draft',
                         timezone='America/New_York', hour=9)
        data = preview(db, mcp_db['admin'], spec, datetime(2026, 11, 2, 1, tzinfo=UTC))
        assert data['scheduled'] == '2026-11-01T09:00:00-05:00'
