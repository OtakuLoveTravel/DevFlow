from sqlalchemy import select,func
from test_api import api_ctx
from task_center.models import User,Task
from task_center.core.security import principal_for_user
from task_center.integrations.records import Conversation,AssistantDraft
from task_center.integrations.staging import stage_one


def proposal(factory):
    with factory() as db:
        conversation=Conversation(owner_id='admin',project_id='project',owner_team_id='team');db.add(conversation);db.commit()
        item=stage_one(db,principal_for_user(db.get(User,'admin')),conversation,None,'confirmed-card',{'title':'原建议标题','owner_ids':['admin'],'assignee_id':'alice','acceptor_id':'admin','due_date':'2099-01-01','acceptance_criteria':'验证通过','deliverable':'可核对的结果'});db.commit()
        return conversation.id,item


def test_conversation_confirmed_card_tracks_real_task_id_status_version_and_repeat_confirm(api_ctx):
    client,login,factory,_=api_ctx;cid,item=proposal(factory);login('admin')
    pending=client.get('/api/v1/conversations/'+cid).json()['drafts'][0]
    assert pending['id']==item['id'] and pending['staged'] is True
    created=client.post('/api/v1/drafts/confirm',json={'draft_ids':[item['id']],'versions':{item['id']:item['version']}})
    assert created.status_code==200,created.text
    real=created.json()[0]['task'];assert real['status']=='draft'
    for index in range(2):
        result=client.patch('/api/v1/tasks/'+real['id'],json={'title':'真实任务标题'+str(index),'expected_version':real['version']})
        assert result.status_code==200,result.text
        real=result.json()
    card=client.get('/api/v1/conversations/'+cid).json()['drafts'][0]
    assert card['staged'] is False and card['status']=='draft'
    assert card['id']==real['id'] and card['id']!=item['id']
    assert card['version']==real['version'] and card['title']==real['title']
    assert card['assistant_draft_id']==item['id'] and card['materialized_task_id']==real['id']
    assert 'draft_id' not in card # 不能把已确认项编辑路由送回已锁死的暂存编号
    again=client.post('/api/v1/drafts/confirm',json={'draft_ids':[item['id']],'versions':{item['id']:item['version']}})
    assert again.status_code==200 and again.json()[0]['already_confirmed'] is True
    assert again.json()[0]['task']['id']==real['id']
    published=client.post('/api/v1/tasks/'+card['id']+'/publish',json={'expected_version':card['version']})
    assert published.status_code==200,published.text
    refreshed=client.get('/api/v1/conversations/'+cid).json()['drafts'][0]
    assert refreshed['status']=='todo' and refreshed['version']==published.json()['version'] and not refreshed['staged']
    with factory() as db:assert db.scalar(select(func.count()).select_from(Task))==1


def test_confirmed_card_does_not_leak_stale_payload_when_real_task_scope_revoked(api_ctx):
    client,login,factory,_=api_ctx;cid,item=proposal(factory);login('admin')
    created=client.post('/api/v1/drafts/confirm',json={'draft_ids':[item['id']],'versions':{item['id']:item['version']}}).json()[0]['task']
    with factory() as db:
        db.get(User,'admin').role='member'
        task=db.get(Task,created['id']);task.project_id='secret';task.title='不可泄漏的真实任务';db.commit()
    result=client.get('/api/v1/conversations/'+cid)
    assert result.status_code==200,result.text
    assert result.json()['drafts']==[]
    assert '不可泄漏的真实任务' not in result.text and '原建议标题' not in result.text


def test_missing_confirmed_task_is_not_shown_again_as_uncreated_proposal(api_ctx):
    client,login,factory,_=api_ctx;cid,item=proposal(factory);login('admin')
    with factory() as db:db.get(AssistantDraft,item['id']).materialized_task_id='missing-task';db.commit()
    result=client.get('/api/v1/conversations/'+cid)
    assert result.status_code==200 and result.json()['drafts']==[]
