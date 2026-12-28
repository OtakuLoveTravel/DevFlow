"""由本人选择下一步。验收轮次变化后，旧分支不能滚入新一轮。"""
from sqlalchemy import select

from task_center.models import Task, TaskEvent, TaskLink
from test_api import api_ctx
from test_test_dispatch import finished
from test_ticket_workflow import TASKS, action, draft


def transfer(client, source, stage, **body):
    return client.post(f"{TASKS}/{source['id']}/dispatch-{stage}",json={
        'expected_version':source['version'], 'assignee_id':'alice', **body})


def finish_own(client, task):
    submitted = action(client, task, 'submit-own',request_id=task['id'],summary='完成验证，附本轮结果')
    assert submitted['status']=='pending_review' and submitted['acceptor_id']=='alice'
    return action(client,submitted,'accept')


def test_personal_requirement_to_operations_has_separate_actions_and_no_automatic_release(api_ctx):
    client, login, factory, _ = api_ctx
    source,_=finished(client,login,'requirement')
    login('alice')
    for stage, kind, confirm in [('development','development',{}), ('test','ticket',{}),
                                 ('operations','ticket',{'test_passed':True})]:
        url=f"{TASKS}/{source['id']}"
        assert 'dispatch_'+stage in client.get(url).json()['allowed_actions']
        if stage=='operations':
            for invalid in ({},{'test_passed':False},{'test_passed':1}):
                assert transfer(client,source,stage,**invalid).status_code in (400,422)
        response=transfer(client,source,stage,**confirm)
        assert response.status_code==200,response.text
        row=response.json()['ticket']
        assert row['type']==kind and row['workflow_stage']==stage and row['status']=='todo'
        assert '导出缺列' in row['title'] and not row['ai_execution_confirmed']
        assert row['assignee_id']==row['acceptor_id']=='alice'
        assert not row['actual_release_at'] and not row['actual_test_at'] and not row['dependency_ids']
        assert not any(k in str(row) for k in ('内部说明','交付细节','私有项目材料'))
        if stage=='operations':
            assert row['fields']['channel']=='运维'
        retry=transfer(client,source,stage,**confirm).json()
        assert retry['reused'] and retry['ticket']['id']==row['id']
        shown=client.get(url).json()
        assert shown[stage+'_ticket_id']==row['id'] and shown[stage+'_dispatched']
        assert 'dispatch_'+stage not in shown['allowed_actions']
        source=finish_own(client,row)
    assert not any(a.startswith('dispatch_') for a in source['allowed_actions'])
    assert transfer(client,source,'operations',test_passed=True).status_code==409
    with factory() as db:
        assert db.query(Task).count()==4 and db.query(TaskLink).count()==3
        assert not db.scalar(select(Task).where(Task.actual_release_at.is_not(None)))
        events=db.scalars(select(TaskEvent).where(TaskEvent.action=='dispatch_operations')).all()
        assert len(events)==1 and events[0].details['test_passed'] is True


def test_only_real_stage_and_authorized_actor_can_continue(api_ctx):
    client,login,factory,_=api_ctx
    source,_=finished(client,login,'development')
    assert transfer(client,source,'development').status_code==409
    assert transfer(client,source,'operations',test_passed=True).status_code==409
    pretend=action(client,draft(client,fields={'channel':'测试'},acceptor_id='admin').json(),'publish')
    login('alice')
    sent=action(client,action(client,pretend,'start'),'submit',summary='做完')
    login('admin')
    ordinary=action(client,sent,'accept')
    assert transfer(client,ordinary,'operations',test_passed=True).status_code==409
    req,_=finished(client,login,'requirement')
    assert transfer(client,req,'development',expected_version=1).status_code==409
    for invalid in ({'assignee_id':'external'},{'project_id':'secret'},{'ai_execution_confirmed':True}):
        assert transfer(client,req,'development',**invalid).status_code==422
    login('bob')
    assert transfer(client,req,'development').status_code==404
    with factory() as db:
        assert db.query(TaskLink).count()==0


def test_requirement_with_active_development_cannot_bypass_it_by_dispatching_tests(api_ctx):
    client,login,_,_=api_ctx
    req,_=finished(client,login,'requirement')
    login('alice')
    child=transfer(client,req,'development').json()['ticket']
    actions=client.get(f"{TASKS}/{req['id']}").json()['allowed_actions']
    assert 'dispatch_test' not in actions
    assert transfer(client,req,'test').status_code==409
    assert transfer(client,finish_own(client,child),'test').status_code==200


def test_returned_upstream_moves_a_submitted_stage_out_of_my_review_queue(api_ctx):
    client,login,_,_=api_ctx
    req,delivery=finished(client,login,'requirement')
    login('alice')
    dev=transfer(client,req,'development').json()['ticket']
    sent=action(client,dev,'submit-own',request_id=dev['id'],summary='等待验收')
    plan='/api/v1/today/plan'
    assert [r['id'] for r in client.get(plan).json()['review']]==[dev['id']]
    login('admin')
    action(client,req,'return_accepted',delivery_id=delivery['id'],reason='口径有变化')
    login('alice')
    view=client.get(plan).json()
    assert not view['review']
    stale,=view['waiting']
    assert stale['id']==dev['id'] and stale['stage_stale'] and stale['dependency_blocked']
    assert not stale.get('can_submit_own') and not stale.get('can_progress')
    assert 'accept' not in client.get(f"{TASKS}/{sent['id']}").json()['allowed_actions']


def test_returned_grandparent_blocks_old_stage_even_after_reacceptance(api_ctx):
    client,login,_,_=api_ctx
    req,delivery=finished(client,login,'requirement')
    login('alice')
    dev=finish_own(client,transfer(client,req,'development').json()['ticket'])
    test=transfer(client,dev,'test',assignee_id='bob').json()['ticket']
    login('bob')
    test=action(client,test,'start')
    login('admin')
    returned=action(client,req,'return_accepted',delivery_id=delivery['id'],reason='导出列需调整')
    login('bob')
    url=f"{TASKS}/{test['id']}"
    old=client.get(url).json()
    assert old['stage_stale'] and old['dependency_blocked'] and not old['related_tasks']
    assert 'submit' not in old['allowed_actions'] and 'submit_own' not in old['allowed_actions']
    assert 'set_ai_execution' not in old['allowed_actions']
    assert client.post(url+'/submit',json={'expected_version':old['version'],'summary':'旧结果'}).status_code==409
    login('alice')
    resent=action(client,returned,'submit',summary='已重新提交')
    login('admin')
    new=action(client,resent,'accept')
    assert client.get(url).json()['stage_stale']
    assert transfer(client,dev,'test').status_code==409
    assert transfer(client,new,'development').json()['ticket']['id']!=dev['id']
