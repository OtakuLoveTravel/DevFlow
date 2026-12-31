"""G07 同一用户的自动化列表、详情与写入守卫一致。"""
import pytest
from sqlalchemy import event

from task_center.automation import subscription_overview
from task_center.core.security import principal_for_user
from task_center.models import User
from task_center.services import TaskService
from test_api import api_ctx
from test_rule_f08 import reopen
from test_rule_f11 import current, post
from test_rule_r01 import linked, finished
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import action


def panel(c, task):
    response = c.get('/api/v1/automation')
    assert response.status_code == 200, response.text
    return next(t for t in response.json()['tasks'] if t['id'] == task['id'])


@pytest.mark.parametrize('mode,op,code', [
    ('normal','submit',None),
    ('handover','submit','ASSIGNMENT_BLOCKED'),
    ('pause','resume','PROJECT_PAUSED'),
    ('stale','progress','DEPENDENCY_BLOCKED'),
    ('coordination','accept','ASSIGNMENT_BLOCKED'),
])
def test_same_actions_and_write_guard(api_ctx, mode, op, code):
    c, login, factory, _ = api_ctx
    parent, _ = finished(c, login, 'development')
    owners = ['admin','bob'] if mode in ('pause','coordination') else ['admin']
    task = action(c, linked(c,parent,mode=='stale',collaborator_ids=['bob'],owner_ids=owners), 'start')
    if mode == 'pause':
        task = action(c,task,'pause',reason='等客户验收')
        change_project(c,'paused')
    if mode == 'stale':
        reopen(c,parent)
    if mode == 'coordination':
        task = action(c,task,'submit',summary='等待交接')
    if mode in ('handover','coordination'):
        downgrade(c)
    login('bob')
    row = panel(c,task)
    assert set(row['allowed_actions']) == set(current(c,task)['allowed_actions'])
    assert (op in row['allowed_actions']) is (not code)
    if mode == 'coordination':
        assert 'reject' in row['allowed_actions']
    result = post(c,task,op,**{'submit':{'summary':'联检'},'progress':{'progress':80}}.get(op,{}))
    if code:
        assert result.status_code == 409 and result.json()['code'] == code
        assert current(c,task)['version'] == task['version']
    else:
        assert result.json()['status'] == 'pending_review'
    if mode == 'pause':
        login('admin')
        change_project(c,'active')
        login('bob')
        assert 'resume' in panel(c,task)['allowed_actions']
        assert action(c,task,'resume')['status'] == 'in_progress'


def test_actions_are_batched_without_full_detail(api_ctx, monkeypatch):
    c, login, factory, _ = api_ctx
    parent, _ = finished(c, login, 'development')

    def read(count):
        with factory() as db:
            actor = principal_for_user(db.get(User,'bob'))
            queries = []
            def trace(conn, cursor, sql, *args):
                queries.append(sql)
            event.listen(db.connection(), 'before_cursor_execute', trace)
            rows = subscription_overview(db,actor,None,None,None)['tasks']
            assert len(rows) == count
            return len(queries)

    with monkeypatch.context() as patch:
        linked(c,parent,True,collaborator_ids=['bob'])
        patch.setattr(TaskService,'task_dict',lambda *_: pytest.fail('不得逐条读完整详情'))
        one = read(1)
    for _ in range(5):
        linked(c,parent,True,collaborator_ids=['bob'])
    assert read(6) == one
