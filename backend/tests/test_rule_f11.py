"""F11 主办降权后，新工作交接与旧版归属分开核实。"""
import pytest
from sqlalchemy import select
from task_center.models import Delivery, TaskEvent
from test_api import api_ctx
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import TASKS, action, draft


def assigned(c):
    return action(c,draft(c,collaborator_ids=['bob'],acceptor_id='admin').json(),'publish')


def post(c,t,op,**args):
    return c.post(TASKS+'/'+t['id']+'/'+op,json=dict(expected_version=t['version'],**args))


def current(c,t):
    return c.get(TASKS+'/'+t['id']).json()


def test_collaborator_preserves_progress_but_needs_handover(api_ctx):
    c,login,factory,_=api_ctx
    login('admin')
    task=assigned(c)
    downgrade(c)
    login('bob')
    row=action(c,task,'start')
    row=action(c,row,'progress',progress=70)
    blocked=post(c,row,'submit',summary='已有材料')
    assert blocked.status_code==409 and blocked.json()['code']=='ASSIGNMENT_BLOCKED'
    assert not {'submit','submit_own'}.intersection(row['allowed_actions'])
    fast=post(c,row,'submit-own',summary='已有材料',request_id='f11-quick-submit')
    assert fast.status_code==409 and fast.json()['code']=='ASSIGNMENT_BLOCKED'
    with factory() as db:
        assert not db.scalar(select(Delivery).filter_by(task_id=row['id']))
    login('admin')
    new=action(c,row,'reassign',assignee_id='bob',collaborator_ids=[],reason='改派给乙')
    login('bob')
    assert action(c,new,'submit',summary='回归通过')['delivery_count']==1


def pending(c,login):
    login('admin')
    row=action(c,action(c,assigned(c),'start'),'submit',summary='已复核现场记录')
    downgrade(c)
    return current(c,row)


def retain(t):
    return dict(reason='已核实交付先于调岗',delivery_id=t['handover_delivery_id'],
                checkpoint_id=t['handover_checkpoint_id'])


def test_retain_only_this_version(api_ctx):
    c,login,factory,_=api_ctx
    row=pending(c,login)
    assert 'accept' not in row['allowed_actions'] and 'reject' in row['allowed_actions']
    assert post(c,row,'accept').json()['code']=='ASSIGNMENT_BLOCKED'
    args=retain(row)
    for invalid in (dict(reason=' '),dict(delivery_id='old'),dict(checkpoint_id='other')):
        assert post(c,row,'retain_delivery',**{**args,**invalid}).status_code in (400,409)
    login('bob')
    assert post(c,row,'retain_delivery',**args).status_code==403
    login('admin')
    verified=action(c,row,'retain_delivery',**args)
    assert verified['status']=='pending_review' and verified['handover_confirmed']
    assert post(c,row,'retain_delivery',**args).status_code==409
    assert action(c,verified,'accept')['assignee_id']=='alice'
    with factory() as db:
        event=db.scalar(select(TaskEvent).filter_by(task_id=row['id'],action='retain_delivery'))
        assert event.actor_id=='admin' and event.details['reason']==args['reason']


def test_role_cycle_and_rejection_expire_confirmation(api_ctx):
    c,login,_,_=api_ctx
    row=pending(c,login)
    approved=action(c,row,'retain_delivery',**retain(row))
    assert c.patch('/api/v1/users/alice',json={'role':'member'}).is_success
    downgrade(c)
    again=current(c,row)
    assert 'accept' not in again['allowed_actions']
    assert post(c,again,'retain_delivery',**retain(row)).status_code==409
    approved=action(c,again,'retain_delivery',**retain(again))
    rejected=action(c,approved,'reject',reason='补齐第二份样表')
    assert post(c,rejected,'submit',summary='第二版').status_code==409
    assigned_to_bob=action(c,rejected,'reassign',assignee_id='bob',collaborator_ids=[],reason='接手')
    v2=action(c,assigned_to_bob,'submit',summary='已补齐')
    assert v2['delivery_count']==2 and not v2.get('handover_confirmed')
    assert action(c,v2,'accept')['assignee_id']=='bob'


def test_paused_and_both_downgraded(api_ctx):
    c,login,_,_=api_ctx
    login('admin')
    paused=action(c,action(c,draft(c).json(),'publish'),'pause',reason='等待')
    change_project(c,'paused')
    downgrade(c)
    assert c.patch('/api/v1/users/bob',json={'role':'viewer'}).is_success
    assert post(c,paused,'resume').status_code==409
    change_project(c,'active')
    item=action(c,paused,'resume')
    assert item['acceptor_blocked'] and item['assignment_blocked']
    fixed=action(c,item,'reassign',acceptor_id='admin',assignee_id='admin',reason='已核实原设备停止')
    assert not fixed.get('assignment_blocked') and not fixed.get('acceptor_blocked')
