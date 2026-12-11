"""会话客户同步原子更新，不覆盖人工锁或跨会话草稿。"""
import pytest
from sqlalchemy import select
from test_api import api_ctx
from task_center.models import Customer,Task,ProjectMember
from task_center.integrations.records import Conversation,DraftMeta,DraftRevision,GenerationRun
from task_center.services import TaskService
from task_center.core.security import principal_for_user
from task_center.models import User
from task_center.core.errors import AppError


def setup(factory,count=2):
    with factory() as db:
        db.add_all([Customer(id='a',name='客户甲'),Customer(id='b',name='客户乙')]);conversation=Conversation(owner_id='admin',project_id='project',owner_team_id='team');other=Conversation(owner_id='admin',project_id='project',owner_team_id='team');db.add_all([conversation,other]);db.commit()
        service=TaskService(db,principal_for_user(db.get(User,'admin')));ids=[]
        for i in range(count):
            row=service.create_task({'title':f'草稿{i}','project_id':'project','owner_team_id':'team','owner_ids':['admin']});ids.append(row['id']);db.add(DraftMeta(task_id=row['id'],conversation_id=conversation.id,source_key='context-'+str(i),locked_fields=[]));db.commit()
        row=service.create_task({'title':'其他会话草稿','project_id':'project','owner_team_id':'team'});db.add(DraftMeta(task_id=row['id'],conversation_id=other.id,source_key='other-context',locked_fields=[]));db.commit()
        return conversation.id,ids,row['id']


def test_patch_customer_updates_only_current_unlocked_drafts_and_repeated_value_is_idempotent(api_ctx):
    c,login,factory,_=api_ctx;ident,ids,foreign=setup(factory);login('admin');path=f'/api/v1/conversations/{ident}/context'
    result=c.patch(path,json={'customer_id':'a'});assert result.status_code==200,result.text
    assert result.json()['customer_id']=='a' and result.json()['updated_drafts']==2
    with factory() as db:
        versions={task:db.get(Task,task).version for task in ids};assert all(db.get(Task,task).customer_id=='a' for task in ids)
        assert db.get(Task,foreign).customer_id is None
        assert all('customer_id' not in db.scalar(select(DraftMeta).where(DraftMeta.task_id==task)).locked_fields for task in ids)
    again=c.patch(path,json={'customer_id':'a'});assert again.json()['updated_drafts']==0
    with factory() as db:assert {task:db.get(Task,task).version for task in ids}==versions
    for customer in ('b','a'):
        switched=c.patch(path,json={'customer_id':customer});assert switched.status_code==200 and switched.json()['updated_drafts']==2
    clear=c.patch(path,json={'customer_id':None});assert clear.status_code==200 and clear.json()['updated_drafts']==2
    with factory() as db:assert all(db.get(Task,task).customer_id is None for task in ids)


def test_patch_skips_locked_customer_and_non_draft_preserving_human_fields(api_ctx):
    c,login,factory,_=api_ctx;ident,ids,_=setup(factory,3);login('admin')
    with factory() as db:
        meta=db.scalar(select(DraftMeta).where(DraftMeta.task_id==ids[0]));meta.locked_fields=['customer_id'];db.get(Task,ids[0]).customer_id='b'
        db.get(Task,ids[1]).status='todo';db.get(Task,ids[2]).title='人工标题';db.scalar(select(DraftMeta).where(DraftMeta.task_id==ids[2])).locked_fields=['title'];db.commit()
    result=c.patch(f'/api/v1/conversations/{ident}/context',json={'customer_id':'a'});assert result.status_code==200,result.text
    assert result.json()['updated_drafts']==1 and result.json()['skipped_drafts']==2
    with factory() as db:
        assert db.get(Task,ids[0]).customer_id=='b' and db.get(Task,ids[1]).customer_id is None
        assert db.get(Task,ids[2]).customer_id=='a' and db.get(Task,ids[2]).title=='人工标题'


@pytest.mark.parametrize('status',['pending','running'])
def test_patch_rejects_active_generation_without_partial_change(api_ctx,status):
    c,login,factory,_=api_ctx;ident,ids,_=setup(factory);login('admin')
    with factory() as db:db.add(GenerationRun(conversation_id=ident,message_id='message',output_message_id='output',logical_id='active',provider='openai',model='test',status=status));db.commit()
    result=c.patch(f'/api/v1/conversations/{ident}/context',json={'customer_id':'a'});assert result.status_code==409
    with factory() as db:assert db.get(Conversation,ident).customer_id is None and all(db.get(Task,task).customer_id is None for task in ids)


@pytest.mark.parametrize('body',[{}, {'customer_id':'missing'},{'customer_id':True},{'customer_id':'a','project_id':'secret'},{'customer_id':[]}])
def test_patch_rejects_invalid_or_expanding_context(api_ctx,body):
    c,login,factory,_=api_ctx;ident,ids,_=setup(factory);login('admin')
    assert c.patch(f'/api/v1/conversations/{ident}/context',json=body).status_code==400
    with factory() as db:assert db.get(Conversation,ident).customer_id is None


def test_patch_owner_and_current_project_access_are_required(api_ctx):
    c,login,factory,_=api_ctx;ident,ids,_=setup(factory);login('alice')
    assert c.patch(f'/api/v1/conversations/{ident}/context',json={'customer_id':'a'}).status_code==404
    login('admin')
    with factory() as db:
        db.get(User,'admin').role='member';db.query(ProjectMember).filter_by(project_id='project',user_id='admin').delete();db.commit()
    assert c.patch(f'/api/v1/conversations/{ident}/context',json={'customer_id':'a'}).status_code==403


def test_mid_sync_failure_rolls_back_conversation_versions_and_revisions(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;ident,ids,_=setup(factory);login('admin');original=TaskService.update_task;calls=[]
    def fail_second(self,task_id,data):
        calls.append(task_id)
        if len(calls)==2:raise AppError('VERSION_CONFLICT','合成版本冲突',409)
        return original(self,task_id,data)
    monkeypatch.setattr(TaskService,'update_task',fail_second)
    result=c.patch(f'/api/v1/conversations/{ident}/context',json={'customer_id':'a'});assert result.status_code==409
    with factory() as db:
        assert db.get(Conversation,ident).customer_id is None
        assert all(db.get(Task,task).customer_id is None and db.get(Task,task).version==1 for task in ids)
        assert not list(db.scalars(select(DraftRevision).where(DraftRevision.source=='context')))
