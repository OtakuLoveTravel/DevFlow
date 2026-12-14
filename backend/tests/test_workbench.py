from sqlalchemy import event

from test_core import ctx, draft
from task_center.core.security import principal_for_user
from task_center.services import TaskService


def test_latest_delivery_indicates_rework_only_until_next_submission(ctx):
    db, admin, alice, bob, _ = ctx
    lead = TaskService(db, principal_for_user(admin))
    dev = TaskService(db, principal_for_user(alice))
    task = draft(db, admin)
    assert lead.list_tasks()[0]["delivery_count"] == 0

    def step(service, action, **payload):
        task.update(service.action(task["id"], action, dict(expected_version=task["version"], **payload)))
        return dev.list_tasks()[0]

    step(lead, "publish")
    step(dev, "start")
    first = step(dev, "submit", summary="第一版")
    assert first["latest_delivery_at"] and not first["returned_for_changes"]
    returned = step(lead, "reject", reason="补回归记录")
    assert returned["returned_for_changes"]
    assert returned["delivery_count"] == 1
    assert TaskService(db, principal_for_user(bob)).list_tasks() == []
    again = step(dev, "submit", summary="补充完成")
    assert not again["returned_for_changes"]
    assert again["delivery_count"] == 2
    assert again["latest_delivery_at"] == dev.get_task(task["id"])["latest_delivery_at"]
    assert not step(lead, "accept")["returned_for_changes"]


def test_delivery_metadata_loaded_as_a_batch(ctx):
    db, admin, *_ = ctx
    service = TaskService(db, principal_for_user(admin))
    for _ in range(6):
        draft(db, admin)
    statements = []

    def record(conn, cursor, statement, *args):
        if "deliveries.created_at" in statement.lower():
            statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        assert len(service.list_tasks()) == 6
        assert len(statements) == 1
    finally:
        event.remove(db.bind, "before_cursor_execute", record)


def test_organization_signals_are_counts_only_and_administrator_only(ctx):
    import pytest
    from task_center import dashboard_analysis
    from task_center.core.errors import AppError
    from task_center.integrations.records import Notification, ReportSubscription

    db, admin, alice, *_ = ctx
    for status in ["sent", "uncertain", "failed", "needs_attention", "preview", "pending"]:
        db.add(Notification(dedupe_key=status, subject="私有主题", body="内容", recipient="a@test", status=status))
    for enabled in (True, False):
        db.add(ReportSubscription(owner_id="admin", team_id="team", status="blocked", enabled=enabled))
    db.commit()
    with pytest.raises(AppError) as error:
        dashboard_analysis.organization_signals(db, principal_for_user(alice))
    assert error.value.status == 403
    assert dashboard_analysis.organization_signals(db, principal_for_user(admin)) == {
        "mail_attention": 3, "blocked_subscriptions": 1,
    }


def test_team_workload_uses_bulk_hours_without_other_project_members(ctx):
    import pytest
    from task_center.dashboard_analysis import team_workload
    from task_center.core.errors import AppError
    from task_center.models import Task, WorkLog

    db, admin, alice, *_ = ctx
    args = dict(team_id='team', start='2026-12-14', end='2026-12-21', db=db)
    with pytest.raises(AppError) as err:
        team_workload(**args, actor=principal_for_user(alice))
    assert err.value.status == 403

    def count(n):
        statements = []
        def record(conn, cursor, stmt, *args):
            statements.append(stmt)
        event.listen(db.bind, "before_cursor_execute", record)
        try:
            result = team_workload(**args, actor=principal_for_user(admin))
            assert result == {'by_member':[{'user_id':'alice','actual_minutes':30*n,'planned_minutes':480}]}
            return len(statements)
        finally:
            event.remove(db.bind, "before_cursor_execute", record)

    for i in range(21):
        t = Task(id=str(i), project_id='project', owner_team_id='team', title='检查', number=f'P{i}',
                 created_by='admin', assignee_id='alice', status='in_progress' if i else 'paused',
                 start_date='2026-12-14', due_date='2026-12-14')
        db.add(t)
        db.flush()
        db.add(WorkLog(task_id=t.id,user_id='alice',work_date='2026-12-14',minutes=30))
        db.commit()
        if i == 1:
            baseline = count(1)
    assert count(20) == baseline
