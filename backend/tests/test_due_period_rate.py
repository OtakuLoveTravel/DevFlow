from io import BytesIO

from docx import Document
from openpyxl import load_workbook

from test_extended import ext_ctx, ext_draft
from task_center.core.security import principal_for_user
from task_center.integrations.reporting import summary, build_excel, build_word
from task_center.models import Task


def test_canonical_deadline_becomes_overdue_only_after_beijing_midnight(ext_ctx, monkeypatch):
    from datetime import datetime, timezone
    from task_center.integrations import reporting
    from task_center.services import TaskService
    db, admin, *_ = ext_ctx
    service = TaskService(db, principal_for_user(admin))
    row = ext_draft(db, admin)
    row = service.update_task(row['id'], dict(expected_version=row['version'], due_date='2028-02-29'))
    service.action(row['id'], 'publish', dict(expected_version=row['version']))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp.astimezone(tz)

    monkeypatch.setattr(reporting, 'datetime', Clock)
    stamp = datetime(2028, 2, 29, 15, 59, 59, tzinfo=timezone.utc)
    assert summary(db, service.actor)['totals']['overdue'] == 0
    stamp = datetime(2028, 2, 29, 16, tzinfo=timezone.utc)
    assert summary(db, service.actor)['totals']['overdue'] == 1


def test_deadline_period_includes_unfinished_and_matches_exports(ext_ctx):
    db, admin, *_ = ext_ctx
    user = principal_for_user(admin)
    period = dict(start='2020-10-01', end='2020-10-10')
    assert summary(db, user, period)['totals']['on_time_rate'] is None
    ids = []
    for i in range(10):
        key = ext_draft(db, admin, f'样本 {i}')['id']
        ids.append(key)
        task = db.get(Task, key)
        task.status = 'todo'
        task.due_date = '2020-10-10' if i == 9 else '2020-10-09'
        db.commit()
    before = summary(db, user, period)
    assert before['totals']['on_time_denominator'] == 9
    assert before['totals']['on_time_rate'] == 0
    task.status = 'accepted'
    task.due_date = '2020-10-09'
    task.accepted_at = '2020-10-09T15:59:59Z'
    db.commit()
    report = summary(db, user, period)
    assert report['totals']['on_time_rate'] == 10
    assert report['totals']['on_time_numerator'] == 1
    assert set(report['closure']['task_ids']['period_due']) == set(ids)
    assert report['closure']['task_ids']['period_on_time'] == [ids[-1]]
    values = dict(load_workbook(BytesIO(build_excel(report)))['统计汇总'].values)
    assert values['区间到期任务按期率（%）'] == values['区间已到期任务数（含未完成）'] == 10
    doc = Document(BytesIO(build_word(report)))
    assert any(row.cells[0].text == '区间到期且按期完成数' and row.cells[1].text == '1'
               for table in doc.tables for row in table.rows)
    task.accepted_at = '2020-10-09T16:00:00Z'
    db.commit()
    assert summary(db, user, period)['totals']['on_time_rate'] == 0
