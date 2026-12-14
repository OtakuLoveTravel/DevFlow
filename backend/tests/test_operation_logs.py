import pytest
from test_extended import ext_ctx, ext_draft
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.extended import operation_logs
from task_center.models import AuditEvent, Task


def test_log_access_and_filters(ext_ctx):
    db, admin, alice, _, _, _ = ext_ctx
    actor = principal_for_user(admin)
    with pytest.raises(AppError) as exc:
        operation_logs(db=db, actor=principal_for_user(alice))
    assert exc.value.status == 403
    ext_draft(db, admin, '发版%排期')
    task = db.scalar(select(Task))
    for i in range(3):
        db.add(AuditEvent(id=str(i), actor_id=alice.id, action='task.edit',
                          created_at=f'2026-12-0{i+1}T16:00:00+00:00',
                          details={'task_id':task.id, 'secret':'sensitive-content'}))
    db.add(AuditEvent(actor_id=admin.id, action='export', details={'task_ids':[task.id]}))
    db.commit()
    def logs(**kwargs):
        return operation_logs(db=db, actor=actor, **kwargs)
    result = logs(operator='甲', task=task.number, action='task.edit', start='2026-12-02', end='2026-12-03', size=1)
    assert result['total'] == 2 and result['items'][0]['id'] == '1'
    assert result['items'][0]['tasks'] == [task.number+' · 发版%排期']
    assert 'sensitive-content' not in str(result)
    assert logs(operator='alice', order='asc', size=1, page=2)['items'][0]['id'] == '1'
    assert logs(task='%排期', action='export')['total'] == 1
    assert not logs(task='不存在')['items']
    for filters in [dict(start='bad'),dict(end='2026-01-01',start='2026-01-02'),dict(size=101)]:
        with pytest.raises(AppError):
            logs(**filters)
