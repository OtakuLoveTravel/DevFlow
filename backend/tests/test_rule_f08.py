"""F08 受阻的交付保持待验收，仅有权限的责任人看到协调项。"""
import pytest
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.inbox import get_notifications, mark
from task_center.models import User
from task_center.workbench import workbench
from test_api import api_ctx
from test_rule_r01 import linked, finished, retrieve
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_rule_f11 import retain
from test_ticket_workflow import TASKS, draft, action


def submit(c, task):
    return action(c,action(c,task,'start'),'submit',summary='送验材料')


def notices(factory, child, user='admin'):
    with factory() as db:
        actor=principal_for_user(db.get(User,user))
        return [r for r in get_notifications(db,actor)['items'] if r.get('task_id')==child['id']]


def check(factory, child, kind):
    row,=notices(factory,child)
    assert row['kind']==kind
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'))
        data=workbench(db,actor,dict(view='review',phase='all'))
        entry=next(r for r in data['items'] if r['id']==child['id'])
        assert entry['phase']==kind
    return row


def reopen(c,p):
    delivery=c.get(TASKS+'/'+p['id']+'/deliveries').json()[0]
    return action(c,p,'return_accepted',reason='补齐资料',delivery_id=delivery['id'])


def redo(c,p):
    return action(c,action(c,p,'submit',summary='新一版'),'accept')


@pytest.mark.parametrize('strict',[False,True])
def test_review_recovers_only_for_ordinary(api_ctx,strict):
    c,login,f,_=api_ctx
    p,d=finished(c,login,'development')
    t=submit(c,linked(c,p,strict))
    old=check(f,t,'review')
    with f() as db:
        mark(db,principal_for_user(db.get(User,'admin')),old['id'],'read')
    p=reopen(c,p)
    wait=check(f,t,'coordination')
    assert wait==check(f,t,'coordination') and wait['next_action']=='open'
    assert 'accept' not in retrieve(c,t)['allowed_actions']
    with f() as db,pytest.raises(AppError) as stale:
        mark(db,principal_for_user(db.get(User,'admin')),old['id'],'open')
    assert stale.value.code=='STALE_NOTIFICATION'
    redo(c,p)
    if strict:
        assert check(f,t,'coordination')['id']==wait['id']
        assert action(c,retrieve(c,t),'reject',reason='旧版需核实')['status']=='in_progress'
        assert [r['kind'] for r in notices(f,t)]==['blocked']
    else:
        fresh=check(f,t,'review')
        assert not fresh['read'] and fresh['id']!=old['id'] and fresh['delivery_id']==old['delivery_id']


def test_old_stage_cannot_reopen_review_after_source_reaccepted(api_ctx):
    from test_stage_dispatch import transfer
    c,login,f,_=api_ctx
    source,_=finished(c,login,'requirement')
    t=submit(c,transfer(c,source,'development').json()['ticket'])
    check(f,t,'review')
    p=reopen(c,source)
    check(f,t,'coordination')
    redo(c,p)
    row=retrieve(c,t)
    assert row['stage_stale'] and 'accept' not in row['allowed_actions']
    check(f,t,'coordination')
    action(c,row,'cancel',reason='重走交接')
    assert not notices(f,t)


def test_two_sources_hidden_and_permission_revoked(api_ctx):
    c,login,f,_=api_ctx
    login('admin')
    def parent(uid):
        return action(c,submit(c,action(c,draft(c,assignee_id=uid,title='来源'+uid,acceptor_id='admin').json(),'publish')),'accept')
    private,visible=parent('bob'),parent('alice')
    item=draft(c,assignee_id='bob',acceptor_id='alice',dependency_ids=[private['id'],visible['id']]).json()
    t=submit(c,action(c,item,'publish'))
    a,b=reopen(c,private),reopen(c,visible)
    first,=notices(f,t,'alice')
    assert first['kind']=='coordination' and private['id'] not in str(first) and '来源bob' not in str(first)
    assert not notices(f,t,'bob')
    redo(c,b)
    assert notices(f,t,'alice')==[first]
    downgrade(c)
    assert not notices(f,t,'alice')


def test_paused_project_recalculates_without_replay(api_ctx):
    c,login,f,_=api_ctx
    p,_=finished(c,login,'development')
    t=submit(c,linked(c,p,False))
    p=reopen(c,p)
    check(f,t,'coordination')
    change_project(c,'paused')
    assert not notices(f,t)
    redo(c,p)
    assert not notices(f,t)
    change_project(c,'active')
    check(f,t,'review')


def test_combined_primary_and_dependency(api_ctx):
    c,login,f,_=api_ctx
    p,_=finished(c,login,'development')
    t=submit(c,linked(c,p,False))
    p=reopen(c,p)
    downgrade(c)
    check(f,t,'coordination')
    row=retrieve(c,t)
    verified=action(c,row,'retain_delivery',**retain(row))
    check(f,t,'coordination')
    assert 'accept' not in verified['allowed_actions']
    redo(c,action(c,p,'reassign',assignee_id='bob',reason='接手'))
    check(f,t,'review')
    assert action(c,retrieve(c,t),'accept')['status']=='accepted'


def test_cancelled_source_preserves_return(api_ctx):
    c,login,f,_=api_ctx
    p,_=finished(c,login,'development')
    t=submit(c,linked(c,p,False))
    action(c,reopen(c,p),'cancel',reason='原需求撤销')
    check(f,t,'coordination')
    row=retrieve(c,t)
    assert not row.get('can_replace_dependency')
    action(c,row,'reject',reason='重新确定来源')
    assert [r['kind'] for r in notices(f,t)]==['blocked']
    assert retrieve(c,t)['can_replace_dependency']
