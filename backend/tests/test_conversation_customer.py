"""助手会话客户固定上下文，不能绕开项目/客户及既有任务权限。"""
from types import SimpleNamespace
from pathlib import Path
import pytest
from sqlalchemy import select,create_engine,inspect
from alembic import command
from alembic.config import Config
from test_api import api_ctx
from test_extended import ext_ctx,ext_draft
from task_center.models import Customer,Task
from task_center.integrations.records import Conversation,Message,DraftMeta
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError


def customers(db):
    db.add_all([Customer(id='customer-a',name='甲客户'),Customer(id='customer-b',name='乙客户')]);db.commit()


def test_http_conversation_customer_independent_of_project_relation_and_private(api_ctx):
    c,login,factory,_=api_ctx
    with factory() as db:customers(db)
    login('admin');result=c.post('/api/v1/conversations',json={'project_id':'project','owner_team_id':'team','customer_id':'customer-a','title':'客户会话'})
    assert result.status_code==200,result.text
    row=result.json();assert row['customer_id']=='customer-a'
    assert c.get('/api/v1/conversations/'+row['id']).json()['customer_id']=='customer-a'
    assert c.get('/api/v1/conversations').json()[0]['customer_id']=='customer-a'
    login('alice');assert c.get('/api/v1/conversations/'+row['id']).status_code==404
    assert c.get('/api/v1/conversations').json()==[]


@pytest.mark.parametrize('customer',['missing',True,[],{}])
def test_invalid_customer_rejected_before_conversation_create(api_ctx,customer):
    c,login,_,_=api_ctx;login('admin')
    result=c.post('/api/v1/conversations',json={'project_id':'project','owner_team_id':'team','customer_id':customer})
    assert result.status_code==400
    assert c.get('/api/v1/conversations').json()==[]


def test_model_drafts_inherit_customer_and_preserve_manual_customer_lock(ext_ctx):
    from task_center.integrations.assistant import persist_drafts
    from task_center.extended import edit_draft
    db,admin,*_=ext_ctx;customers(db);actor=principal_for_user(admin)
    conversation=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team',customer_id='customer-a');db.add(conversation);db.commit();db.info['defer_commit']=True
    first=persist_drafts(db,actor,conversation,SimpleNamespace(logical_id='first'),[{'title':'客户任务','customer_id':'customer-b'}])[0];db.commit()
    assert first['customer_id']=='customer-a'
    changed=edit_draft(first['id'],{'expected_version':first['version'],'patch':{'customer_id':'customer-b'}},db,actor)
    assert 'customer_id' in changed['locked_fields']
    second=persist_drafts(db,actor,conversation,SimpleNamespace(logical_id='second'),[{'task_id':first['id'],'title':'继续完善','customer_id':'customer-a','description':'新说明'}])[0];db.commit()
    assert second['customer_id']=='customer-b' and second['description']=='新说明'


def test_legacy_none_customer_does_not_reset_existing_draft_and_keeps_task_scope(ext_ctx):
    from task_center.integrations.assistant import persist_drafts,execute_tool
    db,admin,alice,*_=ext_ctx;customers(db);conversation=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team');db.add(conversation);db.commit();db.info['defer_commit']=True
    first=persist_drafts(db,principal_for_user(admin),conversation,SimpleNamespace(logical_id='old'),[{'title':'旧任务'}])[0];db.commit()
    from task_center.integrations.records import AssistantDraft
    from task_center.integrations.staging import confirm_staged
    row=db.get(AssistantDraft,first['id']);row.payload={**row.payload,'customer_id':'customer-b'};db.commit()
    updated=persist_drafts(db,principal_for_user(admin),conversation,SimpleNamespace(logical_id='next'),[{'task_id':first['id'],'title':'完善旧稿'}])[0];db.commit()
    assert updated['customer_id']=='customer-b'
    assert list(db.scalars(select(Task)))==[]
    actual=confirm_staged(db,principal_for_user(admin),db.get(AssistantDraft,updated['id']),updated['version'])['task'];db.commit()
    assert actual['status']=='draft'
    assert execute_tool(db,principal_for_user(admin),conversation,SimpleNamespace(logical_id='read'),{'name':'get_task','arguments':{'task_id':actual['id']}})['customer_id']=='customer-b'


def test_task_tools_filter_customer_before_read_write_and_cached_replay(ext_ctx):
    from task_center.integrations.assistant import execute_tool
    db,admin,alice,*_=ext_ctx;customers(db);tasks=[]
    for customer in ('customer-a','customer-b'):
        task=db.get(Task,ext_draft(db,admin)['id']);task.customer_id=customer;task.status='in_progress';tasks.append(task)
    conversation=Conversation(owner_id=alice.id,project_id='project',owner_team_id='team',customer_id='customer-a');db.add(conversation);db.commit();actor=principal_for_user(alice);run=SimpleNamespace(logical_id='tool-message')
    result=execute_tool(db,actor,conversation,run,{'name':'list_my_tasks','arguments':{'customer_id':'customer-b'}})
    assert [task['id'] for task in result['tasks']]==[tasks[0].id]
    with pytest.raises(AppError) as denied:execute_tool(db,actor,conversation,run,{'name':'get_task','arguments':{'task_id':tasks[1].id}})
    assert denied.value.code=='FORBIDDEN'
    update={'name':'update_progress','arguments':{'task_id':tasks[0].id,'expected_version':tasks[0].version,'progress':25}}
    execute_tool(db,actor,conversation,run,update);db.commit()
    tasks[0].customer_id='customer-b';db.commit()
    with pytest.raises(AppError) as denied:execute_tool(db,actor,conversation,run,update)
    assert denied.value.code=='FORBIDDEN' and tasks[0].progress==25


def test_prompt_includes_selected_customer_as_data_without_external_request(ext_ctx):
    from task_center.integrations.assistant import _context
    db,admin,*_=ext_ctx;customers(db)
    conversation=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team',customer_id='customer-a');db.add(conversation);db.flush();message=Message(conversation_id=conversation.id,role='user',content='分析',file_ids=[]);db.add(message);db.commit()
    context=_context(db,principal_for_user(admin),conversation,SimpleNamespace(message_id=message.id,provider='openai'))
    assert 'customer-a' in context[0]['content'] and '甲客户' in context[0]['content']


def test_upgrade_0015_keeps_legacy_conversation_messages_runs_and_foreign_keys(tmp_path):
    root=Path(__file__).resolve().parents[1];cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/legacy.sqlite3')
    command.upgrade(cfg,'0015');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO users(id,name,password_hash,role,active) VALUES('u','成员','hash','member',1)")
        connection.exec_driver_sql("INSERT INTO conversations(id,owner_id,title,created_at,updated_at) VALUES('old','u','旧会话','2026-12-11','2026-12-11')")
        connection.exec_driver_sql("INSERT INTO messages(id,conversation_id,role,content,file_ids,created_at) VALUES('msg','old','user','旧消息','[]','2026-12-11')")
        # GenerationRun的真实必填字段由当前模型默认填充隔离库。
    from sqlalchemy.orm import Session
    from task_center.integrations.records import GenerationRun
    with Session(engine) as db:db.add(GenerationRun(id='run',conversation_id='old',logical_id='legacy-run',message_id='msg',output_message_id='msg',provider='openai',model='test'));db.commit()
    command.upgrade(cfg,'head')
    with engine.connect() as connection:
        assert 'customer_id' in {column['name'] for column in inspect(connection).get_columns('conversations')}
        assert connection.exec_driver_sql("SELECT customer_id FROM conversations WHERE id='old'").scalar() is None
        assert connection.exec_driver_sql("SELECT content FROM messages WHERE id='msg'").scalar()=='旧消息'
        assert connection.exec_driver_sql("SELECT logical_id FROM generation_runs WHERE id='run'").scalar()=='legacy-run'
        assert connection.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    engine.dispose()


def test_independent_task_customer_context_reads_project_default_but_workspace_save_stays_scoped(ext_ctx):
    from task_center.workspace import WorkspaceService
    db,admin,*_=ext_ctx;customers(db);service=WorkspaceService(db,principal_for_user(admin))
    service.save({'project_id':'project','local_directory':'/workspace/project'})
    context=service.context('project','customer-a')
    assert context['customer_id']=='customer-a' and context['customer_name']=='甲客户'
    assert context['git_branch']=='' and context['local_directory']=='/workspace/project' and context['inherited_project_directory']
    with pytest.raises(AppError) as denied:service.save({'project_id':'project','customer_id':'customer-a','local_directory':'/workspace/customer'})
    assert denied.value.code=='VALIDATION_ERROR'


def test_draft_replay_cannot_return_other_customer_conversation_draft(ext_ctx):
    from task_center.integrations.assistant import persist_drafts
    db,admin,*_=ext_ctx;customers(db);actor=principal_for_user(admin)
    first=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team',customer_id='customer-a');second=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team',customer_id='customer-b');db.add_all([first,second]);db.commit();db.info['defer_commit']=True
    persist_drafts(db,actor,first,SimpleNamespace(logical_id='reused-client-message'),[{'title':'甲客户私有草稿'}]);db.commit()
    with pytest.raises(AppError) as denied:persist_drafts(db,actor,second,SimpleNamespace(logical_id='reused-client-message'),[{'title':'乙客户草稿'}])
    assert denied.value.code=='FORBIDDEN'
    from task_center.integrations.records import AssistantDraft
    assert len(list(db.scalars(select(AssistantDraft))))==1 and list(db.scalars(select(Task)))==[]
