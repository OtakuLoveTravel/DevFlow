from test_core import ctx, draft
from task_center.core.security import principal_for_user
from task_center.models import Task
from task_center.services import TaskService
from task_center.workbench import browser_workbench, workbench


def test_desktop_prioritizes_due_before_pagination_and_keeps_default_order(ctx):
    db, admin, alice, *_ = ctx
    actor = principal_for_user(alice)
    lead = TaskService(db, principal_for_user(admin))
    ids = []
    for i in range(12):
        item = draft(db, admin)
        lead.action(item['id'], 'publish', dict(expected_version=item['version']))
        row = db.get(Task, item['id'])
        row.updated_at = f'2026-12-{i+1:02d}T00:00:00+00:00'
        row.due_date = '2026-12-01' if not i else '2026-12-25' if i < 11 else None
        ids.append(row.id)
    db.commit()
    default = workbench(db, actor, {'limit':10})
    assert [i['id'] for i in default['items']] == ids[::-1][:10]
    def page(cursor=None):
        return browser_workbench(actor=actor,db=db,due_first=True,cursor=cursor,q='',limit=10)
    first = page()
    assert first['counts'] == default['counts']
    assert len(first['items']) == 10
    assert first['items'][0]['id'] == ids[0]
    second = page(first['next_cursor'])
    assert [i['id'] for i in first['items']+second['items']] == [ids[0],*ids[10:0:-1],ids[11]]
    assert second['next_cursor'] is None
