"""G08 待协调和可验收的网页、插件、工作台、收件箱口径。"""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from task_center import feature02
from task_center.core.security import Principal, principal_for_user
from task_center.models import User
from task_center.today_plan import get_today_plan, today
from task_center.workbench import workbench
from test_api import api_ctx
from test_rule_f08 import notices, redo, reopen, submit
from test_rule_f11 import current, post, retain
from test_rule_r01 import linked, finished
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import action, draft


def compare(factory, task, phase, group, uid='admin'):
    with factory() as db:
        user = principal_for_user(db.get(User, uid))
        key = SimpleNamespace(id='plugin',user_id=uid,created_by=uid,active=True,expires_at=None,
                              scopes=['workbench:read'],task_types=[])
        agent = Principal(uid,user.role,user.name,key.id,key.scopes,['project'])
        board = workbench(db,user,dict(view='review',phase='all'))
        assert [t['phase'] for t in board['items'] if t['id']==task['id']] == ([phase] if phase else [])
        web = get_today_plan(db,user,today())
        plugin = feature02.execute(db,key,agent,'get_today_plan',{})
        for plan in (web,plugin):
            matches = [(name,row['phase']) for name in ('review','waiting','running','later')
                       for row in plan[name] if row['id']==task['id']]
            assert matches == ([(group,phase)] if group else [])
        for row in plugin.get(group, []):
            if row['id']==task['id']:
                assert not {'acceptor_id','dependency_ids','handover_checkpoint_id','owner_ids',
                            'dependency_tasks','assignment_blocked','assignee_id'} & row.keys()
    assert [m['kind'] for m in notices(factory,task,uid)] == ([phase] if phase else [])


@pytest.mark.parametrize('reason', ['ordinary','strict','downgrade','overlap','strict-overlap'])
def test_coordination_phase_until_last_blocker(api_ctx, reason):
    c, login, factory, _ = api_ctx
    parent, _ = finished(c,login,'development')
    strict = reason.startswith('strict')
    task = submit(c,linked(c,parent,strict))
    compare(factory,task,'review','review')
    if reason != 'downgrade':
        parent = reopen(c,parent)
    if reason == 'downgrade' or 'overlap' in reason:
        downgrade(c)
    compare(factory,task,'coordination','waiting')
    row = current(c,task)
    assert 'reject' in row['allowed_actions'] and 'accept' not in row['allowed_actions']
    assert post(c,row,'accept',round_evidence_confirmed=True).status_code == 409
    if row.get('assignment_blocked'):
        action(c,row,'retain_delivery',**retain(row))
        if 'overlap' in reason:
            compare(factory,task,'coordination','waiting')
            assert c.patch('/api/v1/users/alice',json={'role':'member'}).status_code == 200
    if reason != 'downgrade':
        redo(c,parent)
    if strict:
        compare(factory,task,'coordination','waiting')
        assert action(c,current(c,task),'reject',reason='改用最新轮次')['status'] == 'in_progress'
    else:
        compare(factory,task,'review','review')


def test_personal_deferral_and_pause_take_priority(api_ctx):
    c, login, factory, _ = api_ctx
    parent, _ = finished(c,login,'development')
    task = submit(c,linked(c,parent,False))
    parent = reopen(c,parent)
    plan = c.get('/api/v1/today/plan').json()
    saved = c.post('/api/v1/today/preferences',json=dict(
        request_id='g08-hold',version=plan['version'],day=plan['day'],task_id=task['id'],
        defer_until=(today()+timedelta(days=1)).isoformat()))
    assert saved.is_success, saved.text
    compare(factory,task,'coordination','later')
    change_project(c,'paused')
    compare(factory,task,None,None)
    change_project(c,'active')
    redo(c,parent)
    compare(factory,task,'review','later')


def test_hidden_source_does_not_change_project_scope(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    parent = action(c,submit(c,action(c,draft(c,assignee_id='bob',acceptor_id='admin',
                                             title='仅源任务可见的说明').json(),'publish')),'accept')
    task = submit(c,action(c,draft(c,assignee_id='bob',acceptor_id='alice',
                                 dependency_ids=[parent['id']]).json(),'publish'))
    reopen(c,parent)
    compare(factory,task,'coordination','waiting','alice')
    login('alice')
    row = current(c,task)
    assert row['has_hidden_dependencies'] and parent['id'] not in str(row)
    assert '仅源任务可见的说明' not in str(c.get('/api/v1/today/plan').json())
