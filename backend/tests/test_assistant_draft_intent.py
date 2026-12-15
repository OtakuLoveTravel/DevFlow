from types import SimpleNamespace
import json
import pytest
from sqlalchemy import select
from test_extended import ext_ctx
from task_center.models import User,ProjectMember,Task,File
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.integrations.records import Conversation,Message,DraftMeta,AssistantDraft
from task_center.integrations.assistant import persist_drafts,execute_tool,_context
from task_center.integrations.providers import TOOLS


def setup_conversation(db,admin,alice,bob):
    alice.name='韩诗雨';bob.name='杨宸';alice.weekly_capacity=0
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team');db.add(conv);db.commit();return conv


def message(db,conv,text,when='2026-12-11T02:00:00+00:00',role='user'):
    row=Message(conversation_id=conv.id,role=role,content=text,file_ids=[],created_at=when);db.add(row);db.commit();return row


def run(msg,logical='intent'):
    return SimpleNamespace(logical_id=logical,message_id=msg.id,provider='openai')


def test_exact_people_and_relative_deadline_fill_first_draft_without_capacity_block(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    msg=message(db,conv,'最迟下周二完成。韩诗雨，杨宸负责做任务')
    row=persist_drafts(db,principal_for_user(admin),conv,run(msg),[{'title':'明确指令任务'}])[0]
    assert row['due_date']=='2026-12-15'
    assert set(row['owner_ids'])=={alice.id,bob.id}
    assert row['assignee_id']==alice.id and row['collaborator_ids']==[bob.id]
    assert row['status']=='staged' and row['staged'] is True
    assert list(db.scalars(select(Task)))==[]


def test_fuzzy_people_do_not_invent_assignments_but_clear_deadline_is_applied(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    msg=message(db,conv,'最迟下周二完成。韩思雨，杨辰负责做任务')
    row=persist_drafts(db,principal_for_user(admin),conv,run(msg),[{'title':'姓名待确认','assignee_id':alice.id,'owner_ids':[alice.id]}])[0]
    assert row['due_date']=='2026-12-15' and row['assignee_id'] is None
    assert row['owner_ids']==[admin.id]


def test_later_user_intent_overrides_earlier_only_through_this_run_anchor(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    first=message(db,conv,'韩诗雨负责，截止时间下周二','2026-12-11T02:00:00+00:00')
    message(db,conv,'杨宸负责，截止时间2026-12-20','2026-12-11T03:00:00+00:00',role='assistant')
    later=message(db,conv,'杨宸完成，截止日期本周日','2026-12-12T01:00:00+00:00')
    message(db,conv,'韩诗雨负责，截止时间2027-01-01','2026-12-13T01:00:00+00:00')
    one=persist_drafts(db,principal_for_user(admin),conv,run(first,'first'),[{'title':'第一轮'}])[0]
    assert one['assignee_id']==alice.id and one['due_date']=='2026-12-15'
    two=persist_drafts(db,principal_for_user(admin),conv,run(later,'later'),[{'task_id':one['id'],'description':'修订说明'}])[0]
    assert two['assignee_id']==bob.id and two['owner_ids']==[bob.id] and two['due_date']=='2026-12-13'
    assert two['title']=='第一轮'


def test_historical_relative_deadline_keeps_original_message_business_day(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    message(db,conv,'最迟下周二完成','2024-12-30T16:30:00+00:00') # 北京2024-12-31周二，下周二为2025-01-07
    current=message(db,conv,'继续把任务整理好','2026-12-11T02:00:00+00:00')
    task=persist_drafts(db,principal_for_user(admin),conv,run(current),[{'title':'历史相对日期'}])[0]
    assert task['due_date']=='2025-01-07'


def test_manual_locks_win_over_later_explicit_people_and_deadline(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    first=message(db,conv,'韩诗雨完成，截止时间下周二')
    task=persist_drafts(db,principal_for_user(admin),conv,run(first,'first'),[{'title':'人工锁'}])[0];db.commit()
    meta=db.get(AssistantDraft,task['id']);meta.payload={**meta.payload,'due_date':'2026-12-31'}
    meta.locked_fields=['due_date','assignee_id','owner_ids','collaborator_ids'];db.commit()
    later=message(db,conv,'杨宸负责，截止日期2026-12-20','2026-12-12T02:00:00+00:00')
    changed=persist_drafts(db,principal_for_user(admin),conv,run(later,'later'),[{'task_id':task['id'],'description':'只更新未锁说明'}])[0]
    assert changed['due_date']=='2026-12-31' and changed['assignee_id']==alice.id and changed['owner_ids']==[alice.id]
    assert changed['description']=='只更新未锁说明'


def test_no_user_instruction_does_not_extract_people_or_dates_from_attachments_or_assistant(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    message(db,conv,'韩诗雨负责，截止2026-12-15',role='assistant')
    msg=message(db,conv,'请阅读附件《韩诗雨负责在2026-12-15完成.docx》，整理任务')
    f=File(id='intent-file',filename='韩诗雨负责下周二完成.docx',kind='source',storage_key='intent-file',created_by=admin.id,ready=True,text='杨宸负责，截止2026-12-15',parse_status='ready');db.add(f);db.commit();msg.file_ids=[f.id];db.commit()
    task=persist_drafts(db,principal_for_user(admin),conv,run(msg),[{'title':'从材料分析','type':'bug'}])[0]
    assert task['assignee_id'] is None and task['owner_ids']==[admin.id] and task.get('due_date') is None


def test_context_includes_all_project_members_regardless_of_login(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob);bob.active=False
    db.add(User(id='outside-intent',name='外部保密人员',email='private@test',password_hash='x',role='member'));db.commit()
    msg=message(db,conv,'生成草稿','2024-12-30T16:30:00+00:00')
    prompt=_context(db,principal_for_user(admin),conv,run(msg))[0]['content']
    assert '2024-12-31' in prompt and '星期二' in prompt
    assert '韩诗雨' in prompt and 'alice' in prompt
    assert '杨宸' in prompt and '外部保密人员' not in prompt and 'private@test' not in prompt
    assert '容量' in prompt and '草稿' in prompt and 'due_date' in prompt


def test_tool_schema_real_validation_accepts_nullable_draft_fields_and_owner_collaborators(ext_ctx):
    from jsonschema import Draft202012Validator
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob);msg=message(db,conv,'创建草稿')
    args={'drafts':[{'title':'完整字段','owner_ids':[alice.id,bob.id],'assignee_id':alice.id,'collaborator_ids':[bob.id],'acceptor_id':admin.id,'due_date':'2026-12-15','priority':'high','execution_mode':'standard'}]}
    schema=next(item['parameters'] for item in TOOLS if item['name']=='draft_tasks')
    assert list(Draft202012Validator(schema).iter_errors(args))==[]
    result=execute_tool(db,principal_for_user(admin),conv,run(msg),{'name':'draft_tasks','arguments':args})['drafts'][0];db.commit()
    assert set(result['owner_ids'])=={alice.id,bob.id} and result['collaborator_ids']==[bob.id]
    cleared=execute_tool(db,principal_for_user(admin),conv,SimpleNamespace(logical_id='clear'),{'name':'draft_tasks','arguments':{'drafts':[{'task_id':result['id'],'assignee_id':None,'collaborator_ids':[],'due_date':None}]}})['drafts'][0]
    assert cleared['assignee_id'] is None and cleared['collaborator_ids']==[] and cleared['due_date'] is None
    assert list(Draft202012Validator(schema).iter_errors({'drafts':[{'title':'坏结构','owner_ids':'alice'}]}))


def test_bad_project_person_ids_are_rejected_by_shared_acl(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    db.add(User(id='outside-intent',name='不在项目',email='outside@test',password_hash='x',role='member'));db.commit()
    with pytest.raises(AppError) as error:persist_drafts(db,principal_for_user(admin),conv,SimpleNamespace(logical_id='bad'),[{'title':'越权人员','owner_ids':['outside-intent']}])
    assert error.value.code=='VALIDATION_ERROR'


def test_duplicate_exact_name_is_not_guessed_and_deadline_still_lands(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    bob.name=alice.name;db.commit();msg=message(db,conv,'韩诗雨负责，截止日期2026-12-15')
    row=persist_drafts(db,principal_for_user(admin),conv,run(msg),[{'title':'同名'}])[0]
    assert row['assignee_id'] is None and row['owner_ids']==[admin.id] and row['due_date']=='2026-12-15'


@pytest.mark.parametrize('text,expected',[
 ('最迟本周日完成',{'due_date':'2026-12-13'}),
 ('最迟下周一完成',{'due_date':'2026-12-14'}),
 ('截止日期2027-01-01',{'due_date':'2027-01-01'}),
 ('截止日期清空',{'due_date':None}),
 ('不设置截止日期',{'due_date':None}),
 ('不要修改截止日期2026-12-15',{}),
 ('报告日期2026-12-15',{}),
 ('实际完成日期2026-12-15',{}),
 ('```韩诗雨负责，截止2026-12-15```',{}),
 ('> 韩诗雨负责，截止2026-12-15',{}),
])
def test_conservative_date_instructions_only_in_real_user_text(ext_ctx,text,expected):
    from task_center.integrations.draft_intent import explicit_draft_intent
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob);msg=message(db,conv,text)
    assert explicit_draft_intent(db,conv,run(msg))['fields']==expected


def test_relative_date_respects_real_timestamp_order_not_iso_offset_sort(ext_ctx):
    from task_center.integrations.draft_intent import explicit_draft_intent
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    earlier=message(db,conv,'截止日期下周二','2026-12-11T10:00:00+08:00')
    message(db,conv,'截止日期2027-01-01','2026-12-11T04:00:00+00:00')
    assert explicit_draft_intent(db,conv,run(earlier))['fields']['due_date']=='2026-12-15'


def test_partial_update_changes_only_explicit_owner_due_preserving_bug_title_and_type(ext_ctx):
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    first=message(db,conv,'生成一个缺陷草稿')
    task=persist_drafts(db,principal_for_user(admin),conv,run(first,'partial-first'),[{'title':'原缺陷标题','type':'bug'}])[0];db.commit()
    later=message(db,conv,'韩诗雨负责，截止时间下周二','2026-12-12T02:00:00+00:00')
    changed=execute_tool(db,principal_for_user(admin),conv,run(later,'partial-later'),{'name':'draft_tasks','arguments':{'drafts':[{'task_id':task['id']}]}})['drafts'][0]
    assert changed['title']=='原缺陷标题' and changed['type']=='bug'
    assert changed['owner_ids']==[alice.id] and changed['due_date']=='2026-12-15'


def test_generated_suggestions_do_not_create_task_relations_or_accept_real_task_targets(ext_ctx):
    from task_center.models import TaskOwner,TaskCollaborator,TaskFile
    from task_center.services import TaskService
    db,admin,alice,bob,*_=ext_ctx;conv=setup_conversation(db,admin,alice,bob)
    msg=message(db,conv,'韩诗雨，杨宸负责，截止时间下周二')
    result=execute_tool(db,principal_for_user(admin),conv,run(msg),{'name':'draft_tasks','arguments':{'drafts':[{'title':'只暂存','execution_mode':'remote'}]}})['drafts'][0];db.commit()
    assert result['staged'] and result['execution_mode']=='remote'
    for model in (Task,TaskOwner,TaskCollaborator,TaskFile):assert list(db.scalars(select(model)))==[]
    actual=TaskService(db,principal_for_user(admin)).create_task({'title':'人工真实草稿','type':'bug','project_id':'project','owner_team_id':'team'})
    with pytest.raises(AppError) as denied:execute_tool(db,principal_for_user(admin),conv,SimpleNamespace(logical_id='real-task-target'),{'name':'draft_tasks','arguments':{'drafts':[{'task_id':actual['id'],'title':'禁止模型绕过确认'}]}})
    assert denied.value.code=='NOT_FOUND'
    assert db.get(Task,actual['id']).title=='人工真实草稿' and len(list(db.scalars(select(Task))))==1


def test_retry_uses_selected_model_preserving_message_and_logical_id(ext_ctx,monkeypatch):
    from task_center import extended
    from task_center.integrations.records import GenerationRun
    db,admin,alice,bob,*_=ext_ctx
    conv=setup_conversation(db,admin,alice,bob)
    msg=message(db,conv,'整理需求')
    output=message(db,conv,'',role='assistant')
    old=GenerationRun(conversation_id=conv.id,message_id=msg.id,output_message_id=output.id,
                      logical_id='same-action',provider='openai',model='denied',status='error')
    db.add(old);db.commit()
    monkeypatch.setenv('LLM_BASE_URL','https://model.test/v1')
    monkeypatch.setenv('LLM_API_KEY','test')
    monkeypatch.setenv('LLM_MODELS','denied,available')
    monkeypatch.setattr(extended,'start_run',lambda ident:None)
    def retry(model):
        return extended.retry_generation(conv.id,old.id,db,principal_for_user(admin),body={'provider':'openai','model':model})
    with pytest.raises(AppError) as exc:
        retry('unknown')
    assert exc.value.code=='MODEL_NOT_ALLOWED'
    db.rollback()
    new=db.get(GenerationRun,retry('available')['run_id'])
    assert new.model=='available' and old.model=='denied'
    assert new.message_id==msg.id and new.logical_id==old.logical_id
    assert db.query(Message).count()==3
    with pytest.raises(AppError) as exc:
        retry('available')
    assert exc.value.code=='GENERATION_RUNNING'
