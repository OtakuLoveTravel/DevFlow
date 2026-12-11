"""未确认建议不写任务，确认幂等且与发布分离。"""
import pytest
from sqlalchemy import select,func
from test_api import api_ctx
from task_center.models import Task,User,Customer
from task_center.integrations.records import Conversation,AssistantDraft
from task_center.integrations.staging import stage_one
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError


def proposal(factory):
    with factory() as db:
        c=Conversation(owner_id='admin',project_id='project',owner_team_id='team');db.add(c);db.commit()
        before=db.scalar(select(func.count()).select_from(Task))
        row=stage_one(db,principal_for_user(db.get(User,'admin')),c,None,'proposal-one',{'title':'待确认','owner_ids':['admin']});db.commit()
        assert db.scalar(select(func.count()).select_from(Task))==before
        return c.id,row,before


def test_stage_confirm_is_explicit_idempotent_and_does_not_publish(api_ctx):
    client,login,factory,_=api_ctx;cid,row,before=proposal(factory);login('admin')
    read=client.get('/api/v1/conversations/'+cid);assert read.status_code==200 and read.json()['drafts'][0]['staged']
    result=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:row['version']}})
    assert result.status_code==200,result.text
    task=result.json()[0]['task'];assert task['status']=='draft'
    again=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:row['version']}})
    assert again.status_code==200 and again.json()[0]['task']['id']==task['id']
    with factory() as db:assert db.scalar(select(func.count()).select_from(Task))==before+1


def test_human_edit_locks_model_and_confirmation_requires_current_version(api_ctx):
    client,login,factory,_=api_ctx;cid,row,before=proposal(factory);login('admin')
    edited=client.patch('/api/v1/drafts/'+row['id'],json={'patch':{'title':'人工标题'},'expected_version':1});assert edited.status_code==200,edited.text
    with factory() as db:
        c=db.get(Conversation,cid);updated=stage_one(db,principal_for_user(db.get(User,'admin')),c,None,'another',{'title':'模型覆盖'},target_id=row['id']);db.commit();assert updated['title']=='人工标题'
    result=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:1}});assert result.status_code==409
    with factory() as db:assert db.scalar(select(func.count()).select_from(Task))==before


def test_private_stage_and_context_sync_without_tasks(api_ctx):
    client,login,factory,_=api_ctx;cid,row,before=proposal(factory)
    with factory() as db:db.add(Customer(id='stage-customer',name='客户'));db.commit()
    login('alice');assert client.patch('/api/v1/drafts/'+row['id'],json={'patch':{'title':'越权'},'expected_version':1}).status_code==404
    login('admin');result=client.patch('/api/v1/conversations/'+cid+'/context',json={'customer_id':'stage-customer'});assert result.status_code==200,result.text
    with factory() as db:
        stage=db.get(AssistantDraft,row['id']);assert stage.payload['customer_id']=='stage-customer' and 'customer_id' not in stage.locked_fields
        assert db.scalar(select(func.count()).select_from(Task))==before


def test_operation_replay_does_not_reapply_earlier_model_patch(api_ctx):
    _,_,factory,_=api_ctx;cid,row,_=proposal(factory)
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));conversation=db.get(Conversation,cid)
        first=stage_one(db,actor,conversation,None,'update-one',{'description':'旧模型建议'},target_id=row['id'])
        second=stage_one(db,actor,conversation,None,'update-two',{'description':'新模型建议'},target_id=row['id'])
        replay=stage_one(db,actor,conversation,None,'update-one',{'description':'旧模型建议'},target_id=row['id'])
        assert replay['description']=='新模型建议' and replay['version']==second['version']


def test_confirm_defaults_start_today_and_owner_acceptor(api_ctx):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    client,login,factory,_=api_ctx;_,row,_=proposal(factory);login('admin')
    result=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:1}})
    assert result.status_code==200,result.text
    task=result.json()[0]['task'];assert task['start_date']==datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    assert task['acceptor_id']=='admin' and task['owner_ids']==['admin']


def test_legacy_migration_preserves_payload_and_archive_and_does_not_move_manual_drafts(api_ctx):
    from task_center.services import TaskService
    from task_center.integrations.records import DraftMeta
    from task_center.integrations.staging import migrate_legacy_drafts
    from sqlalchemy import text
    _,_,factory,_=api_ctx
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));svc=TaskService(db,actor)
        c=Conversation(owner_id='admin',project_id='project',owner_team_id='team');db.add(c);db.commit()
        wrong=svc.create_task({'title':'助手误写','project_id':'project','owner_team_id':'team','owner_ids':['admin']})
        from task_center.models import TaskEvent
        db.add(TaskEvent(task_id=wrong['id'],actor_id=actor.id,action='edit',details={'description':'未确认建议的旧版编辑'}));db.commit()
        manual=svc.create_task({'title':'手工草稿','project_id':'project','owner_team_id':'team'})
        db.add(DraftMeta(task_id=wrong['id'],conversation_id=c.id,source_key='legacy-one',locked_fields=['title']));db.commit()
        result=migrate_legacy_drafts(db,actor,c.id,[wrong['id']]);db.commit();assert result['migrated']==1
        assert db.get(Task,wrong['id']) is None and db.get(Task,manual['id']) is not None
        stage=db.scalar(select(AssistantDraft).where(AssistantDraft.source_key=='legacy-one'))
        assert stage.payload['title']=='助手误写' and stage.locked_fields==['title']
        assert stage.legacy_archive['task']['id']==wrong['id'] and stage.legacy_archive['rows']['task_events']
        assert not db.execute(text('PRAGMA foreign_key_check')).all()


def test_legacy_migration_refuses_worklogs_without_half_changes(api_ctx):
    from task_center.services import TaskService
    from task_center.integrations.records import DraftMeta
    from task_center.integrations.staging import migrate_legacy_drafts
    from task_center.models import WorkLog
    _,_,factory,_=api_ctx
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));svc=TaskService(db,actor)
        c=Conversation(owner_id='admin',project_id='project',owner_team_id='team');db.add(c);db.commit()
        ids=[]
        for i in range(2):
            task=svc.create_task({'title':'旧建议'+str(i),'project_id':'project','owner_team_id':'team'});ids.append(task['id']);db.add(DraftMeta(task_id=task['id'],conversation_id=c.id,source_key='unsafe-'+str(i),locked_fields=[]));db.commit()
        db.add(WorkLog(task_id=ids[1],user_id='admin',work_date='2026-12-11',minutes=5));db.commit()
        with pytest.raises(AppError):migrate_legacy_drafts(db,actor,c.id,ids)
        db.rollback();assert all(db.get(Task,i) for i in ids) and not db.scalar(select(AssistantDraft))


def test_confirmed_proposal_cannot_be_model_updated_and_task_is_unchanged(api_ctx):
    client,login,factory,_=api_ctx;cid,row,_=proposal(factory);login('admin')
    created=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id']],'versions':{row['id']:1}}).json()[0]['task']
    with factory() as db:
        with pytest.raises(AppError) as error:stage_one(db,principal_for_user(db.get(User,'admin')),db.get(Conversation,cid),None,'after-confirm',{'title':'偷偷修改'},target_id=row['id'])
        assert error.value.code=='DRAFT_CONFIRMED' and db.get(Task,created['id']).title=='待确认'
    assert client.patch('/api/v1/drafts/'+row['id'],json={'patch':{'title':'仍为建议'},'expected_version':2}).status_code==409


def test_bulk_confirmation_rolls_back_previous_created_task_when_later_version_fails(api_ctx):
    client,login,factory,_=api_ctx;cid,row,before=proposal(factory);login('admin')
    with factory() as db:
        second=stage_one(db,principal_for_user(db.get(User,'admin')),db.get(Conversation,cid),None,'second-confirm',{'title':'第二条'});db.commit()
    result=client.post('/api/v1/drafts/confirm',json={'draft_ids':[row['id'],second['id']],'versions':{row['id']:1,second['id']:999}})
    assert result.status_code==409
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Task))==before
        assert db.get(AssistantDraft,row['id']).materialized_task_id is None
