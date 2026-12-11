from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace


def test_user_fields_are_excel_text_not_formulas():
    from task_center.integrations.reporting import build_excel
    from openpyxl import load_workbook
    report = {'tasks': [{'number':'TC-1','title':'=HYPERLINK("https://evil")','status':'todo','estimated_minutes':60}], 'totals': {}, 'by_member': [], 'by_project': [], 'filters':{}}
    workbook = load_workbook(BytesIO(build_excel(report)))
    cells = list(workbook['任务明细'].values)
    assert any('=HYPERLINK' in str(v) for row in cells for v in row)
    for row in workbook['任务明细']:
        for cell in row:
            assert cell.data_type != 'f'


def test_beijing_period_boundary():
    from task_center.integrations.reporting import in_period
    assert in_period('2026-12-31T16:00:00+00:00', '2027-01-01', '2027-01-02')
    assert not in_period('2026-12-31T15:59:59+00:00', '2027-01-01', '2027-01-02')
    assert not in_period('2027-01-01T16:00:00+00:00', '2027-01-01', '2027-01-02')


def test_partial_model_output_does_not_create_invented_drafts():
    from task_center.integrations.assistant import extract_drafts
    assert extract_drafts('供应商暂不可用') == []
    assert extract_drafts('{"drafts": [') == []
    assert extract_drafts('```json\n{"drafts":[{"title":"真实草稿"}]}\n```') == [{'title':'真实草稿'}]


def test_smtp_missing_secret_does_not_send():
    import pytest
    from task_center.integrations.mail import secret_value
    from task_center.core.errors import AppError
    account = SimpleNamespace(secret_env='TASK_CENTER_ABSENT_TEST_SECRET', secret_file='', encrypted_secret='')
    with pytest.raises(AppError) as error:
        secret_value(account)
    assert error.value.code == 'MAIL_SECRET_MISSING'


import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from task_center.core.database import Base
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError
from task_center.models import User, Team, TeamMember, Project, ProjectMember, ProjectTeam, Task, WorkLog
from task_center.integrations.records import (Notification, MailAccount, Conversation, GenerationRun, Message, DraftMeta, Setting)


@pytest.fixture
def ext_ctx(tmp_path,monkeypatch):
    from task_center import extended
    from task_center.integrations import assistant, mail, operations
    engine=create_engine(f'sqlite:///{tmp_path}/test.sqlite3',connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine); factory=sessionmaker(engine,expire_on_commit=False)
    monkeypatch.setattr(extended,'SessionLocal',factory); monkeypatch.setattr(assistant,'SessionLocal',factory)
    monkeypatch.setattr(operations,'engine',engine); monkeypatch.setattr(operations,'DATA_DIR',tmp_path)
    for path in ('db','files','backups','snapshots'): (tmp_path/path).mkdir(exist_ok=True)
    with factory() as db:
        a=User(id='admin',name='主管',email='admin@test',password_hash='x',role='admin',email_verified=True)
        b=User(id='alice',name='甲',email='a@test',password_hash='x',role='member',email_verified=True)
        c=User(id='bob',name='乙',email='b@test',password_hash='x',role='member')
        db.add_all([a,b,c]); db.flush()
        db.add(Team(id='team',name='研发',manager_id=a.id)); db.add(Project(id='project',name='项目')); db.flush()
        db.add_all([ProjectTeam(project_id='project',team_id='team'),ProjectMember(project_id='project',user_id=a.id,role='manager'),ProjectMember(project_id='project',user_id=b.id),ProjectMember(project_id='project',user_id=c.id),TeamMember(team_id='team',user_id=a.id,role='manager'),TeamMember(team_id='team',user_id=b.id),TeamMember(team_id='team',user_id=c.id)])
        db.commit(); yield db,a,b,c,factory,tmp_path
    engine.dispose()


def ext_draft(db,admin,title='测试任务'):
    from task_center.services import TaskService
    return TaskService(db,principal_for_user(admin)).create_task({'title':title,'project_id':'project','owner_team_id':'team','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'结果正确'})


def test_outbox_preview_is_transactional_and_deduplicated(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.mail import enqueue_notification
    db,admin,alice,bob,_,_=ext_ctx; service=TaskService(db,principal_for_user(admin))
    task=ext_draft(db,admin); task=service.action(task['id'],'publish',{'expected_version':task['version']})
    rows=list(db.scalars(select(Notification))); assert len(rows)==1; assert rows[0].status=='preview'
    enqueue_notification(db,db.get(Task,task['id']),'publish'); db.commit()
    assert len(list(db.scalars(select(Notification))))==1
    assert service.get_task(task['id'])['status']=='todo'


def test_report_uses_work_date_and_original_worker_after_reassign(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin)); worker=TaskService(db,principal_for_user(alice))
    t=ext_draft(db,admin); t=manager.action(t['id'],'publish',{'expected_version':1})
    worker.log_work(t['id'],{'work_date':'2026-12-31','minutes':90})
    worker.log_work(t['id'],{'work_date':'2027-01-01','minutes':30})
    manager.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'调整'})
    report=summary(db,principal_for_user(admin),{'start':'2027-01-01','end':'2027-02-01'})
    assert report['totals']['actual_minutes']==30
    assert next(r for r in report['by_member'] if r['user_id']=='alice')['actual_minutes']==30
    assert next(r for r in report['by_member'] if r['user_id']=='bob')['actual_minutes']==0


def test_weekly_snapshot_is_immutable_and_single_delivery(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.services import TaskService
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    ext_draft(db,admin)
    first=weekly_snapshot(db,actor,'team','2026-12-07',['admin@test'],True)
    ext_draft(db,admin,'后来新增')
    second=weekly_snapshot(db,actor,'team','2026-12-07',['admin@test'],True)
    assert first['snapshot_id']==second['snapshot_id']
    assert len(first['tasks'])==len(second['tasks'])==1
    assert len(list(db.scalars(select(Notification).where(Notification.dedupe_key.like('weekly:%')))))==1


def test_export_rejects_unrelated_task_even_if_id_known(ext_ctx):
    from task_center.extended import _export_report
    db,admin,alice,bob,_,_=ext_ctx; task=ext_draft(db,admin)
    with pytest.raises(AppError) as err: _export_report(db,principal_for_user(bob),{'task_ids':task['id']})
    assert err.value.code=='NOT_FOUND'
    assert len(_export_report(db,principal_for_user(admin),{'task_ids':task['id']})['tasks'])==1


def test_assistant_draft_retry_and_manual_field_protection(ext_ctx):
    from task_center.integrations.assistant import persist_drafts
    from task_center.extended import edit_draft
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team'); db.add(conv); db.flush()
    run=SimpleNamespace(logical_id='input-one'); db.info['defer_commit']=True
    first=persist_drafts(db,actor,conv,run,[{'title':'根据材料生成'}]); db.commit()
    replay=persist_drafts(db,actor,conv,run,[{'title':'根据材料生成'}]); db.commit()
    assert first[0]['id']==replay[0]['id']; assert len(list(db.scalars(select(Task))))==1
    edited=edit_draft(first[0]['id'],{'expected_version':first[0]['version'],'patch':{'title':'人工确认标题'}},db,actor)
    newrun=SimpleNamespace(logical_id='input-two')
    result=persist_drafts(db,actor,conv,newrun,[{'task_id':first[0]['id'],'title':'模型改错标题','description':'可更新内容'}]); db.commit()
    assert result[0]['title']=='人工确认标题'
    assert result[0]['description']=='可更新内容'
    assert result[0]['status']=='draft'
    again=persist_drafts(db,actor,conv,newrun,[{'task_id':first[0]['id'],'title':'模型改错标题','description':'可更新内容'}]); db.commit()
    assert again[0]['version']==result[0]['version']


def test_model_not_configured_keeps_message_and_error_event(ext_ctx,monkeypatch):
    from task_center import extended
    from task_center.integrations import assistant
    from task_center.integrations.records import GenerationEvent
    db,admin,alice,bob,factory,_=ext_ctx; actor=principal_for_user(admin)
    db.add(Setting(key='model_config',value={'providers':[],'default_provider':'openai','default_model':'','max_concurrency':2})); db.commit()
    conv=extended.create_conversation({'title':'材料任务','project_id':'project','owner_team_id':'team'},db,actor)
    monkeypatch.setattr(extended,'start_run',lambda run_id:None)
    result=extended.add_message(conv['id'],{'content':'请分析材料'},db,actor)
    assistant.execute_run(result['run_id']); db.expire_all()
    run=db.get(GenerationRun,result['run_id']); assert run.status=='error'
    assert db.get(Message,run.message_id).content=='请分析材料'
    event=db.scalar(select(GenerationEvent).where(GenerationEvent.run_id==run.id,GenerationEvent.type=='error'))
    assert event.data['code']=='MODEL_NOT_CONFIGURED'
    assert list(db.scalars(select(Task)))==[]


def test_online_backup_and_independent_restore_reject_corruption(ext_ctx,tmp_path):
    from task_center.integrations.operations import create_backup,restore_backup
    db,admin,alice,bob,factory,root=ext_ctx
    t=ext_draft(db,admin)
    backup=create_backup(db,principal_for_user(admin)); destination=root/'restored'
    restored=restore_backup(root/'backups'/backup['storage_key'],destination)
    assert restored['restored'] is True
    import sqlite3
    with sqlite3.connect(destination/'db'/'task-center.sqlite3') as restored_db:
        assert restored_db.execute('select title from tasks where id=?',(t['id'],)).fetchone()[0]=='测试任务'
    with pytest.raises(AppError) as err: restore_backup(root/'backups'/backup['storage_key'],destination)
    assert err.value.code=='RESTORE_TARGET_NOT_EMPTY'
    path=root/'backups'/backup['storage_key']/'database.sqlite3'; path.write_bytes(path.read_bytes()+b'corrupt')
    with pytest.raises(AppError) as err: restore_backup(root/'backups'/backup['storage_key'],root/'bad-restore')
    assert err.value.code=='BACKUP_INVALID'


def test_model_adapters_normalize_real_stream_shapes(monkeypatch):
    import httpx
    from task_center.integrations.providers import stream_provider
    monkeypatch.setenv('UNIT_LLM_TOKEN','test-token')
    old_client=httpx.Client
    calls=[]
    def transport(request):
        calls.append(request)
        if request.url.path.endswith('/responses'):
            data='data: {"type":"response.output_text.delta","delta":"回答"}\n\ndata: {"type":"response.completed","response":{"usage":{"output_tokens":1}}}\n\n'
        else:
            data='data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"回答"}}\n\ndata: {"type":"message_delta","usage":{"output_tokens":1}}\n\ndata: {"type":"message_stop"}\n\n'
        return httpx.Response(200,content=data,headers={'content-type':'text/event-stream'})
    monkeypatch.setattr(httpx,'Client',lambda *a,**kw:old_client(transport=httpx.MockTransport(transport),**kw))
    for name,mode in [('openai','responses'),('anthropic','messages')]:
        provider={'name':name,'api_mode':mode,'base_url':'https://example.test/v1','api_key_env':'UNIT_LLM_TOKEN'}
        events=list(stream_provider({'timeout_seconds':5},provider,'model',[{'role':'user','content':'测试'}],tools=False))
        assert events[0]=={'type':'text_delta','text':'回答'}
        assert events[1]['usage']['output_tokens']==1
    assert len(calls)==2


@pytest.mark.parametrize('start,end',[('wrong','2027-01-01'),('2027-01-02','2027-01-01'),('2027-01-01','2027-01-01')])
def test_report_rejects_invalid_periods(ext_ctx,start,end):
    from task_center.integrations.reporting import summary
    db,admin,*_=ext_ctx
    with pytest.raises(AppError) as err: summary(db,principal_for_user(admin),{'start':start,'end':end})
    assert err.value.code=='VALIDATION_ERROR'


@pytest.mark.parametrize('body',[{'weekday':7},{'time':'25:00'},{'time':'1:30'},{'recipients':['bad-email']}])
def test_subscription_rejects_invalid_schedule(body):
    from task_center.extended import _validate_subscription
    with pytest.raises(AppError) as err: _validate_subscription(body)
    assert err.value.code=='VALIDATION_ERROR'


def test_private_conversations_are_not_visible_to_other_members_or_admin(ext_ctx):
    from task_center.extended import create_conversation,get_conversation
    db,admin,alice,bob,_,_=ext_ctx
    conv=create_conversation({'title':'个人私有'},db,principal_for_user(alice))
    for other in (admin,bob):
        with pytest.raises(AppError) as err: get_conversation(conv['id'],db,principal_for_user(other))
        assert err.value.code=='NOT_FOUND'


def test_member_cannot_change_model_settings_or_mail_accounts(ext_ctx):
    from task_center.extended import update_model_config,add_mail_account
    db,admin,alice,bob,_,_=ext_ctx
    for operation,args in [(update_model_config,({},)),(add_mail_account,({'email':'evil@test','smtp_host':'smtp.qq.com'},))]:
        with pytest.raises(AppError) as err: operation(*args,db,principal_for_user(alice))
        assert err.value.code=='FORBIDDEN'


def test_model_request_requires_approved_model_and_host(monkeypatch):
    from task_center.integrations.providers import resolve_provider
    monkeypatch.setenv('MODEL_TEST_SECRET','present')
    provider={'name':'openai','base_url':'https://unapproved.test/v1','models':['approved'],'api_key_env':'MODEL_TEST_SECRET'}
    config={'providers':[provider],'default_provider':'openai','default_model':'approved','allowed_hosts':[]}
    with pytest.raises(AppError) as err: resolve_provider(config)
    assert err.value.code=='MODEL_HOST_FORBIDDEN'
    config['allowed_hosts']=['unapproved.test']
    with pytest.raises(AppError) as err: resolve_provider(config,model='other-model')
    assert err.value.code=='MODEL_NOT_ALLOWED'


def test_uncertain_notification_cannot_be_retried_without_review(ext_ctx):
    from task_center.extended import retry_notification,resolve_notification
    db,admin,*_=ext_ctx
    note=Notification(dedupe_key='uncertain',team_id='team',recipient='admin@test',subject='待核对',body='待核对',status='uncertain'); db.add(note); db.commit()
    with pytest.raises(AppError) as err: retry_notification(note.id,db,principal_for_user(admin))
    assert err.value.code=='INVALID_TRANSITION'
    resolved=resolve_notification(note.id,{'sent':True},db,principal_for_user(admin))
    assert resolved['status']=='sent'


def test_async_export_is_snapshot_and_download_checks_current_permission(ext_ctx,monkeypatch):
    from task_center import extended
    from task_center.services import TaskService
    from task_center.integrations.records import ExportJob
    from openpyxl import load_workbook
    db,admin,alice,bob,factory,root=ext_ctx; actor=principal_for_user(admin)
    task=ext_draft(db,admin,'创建时标题')
    job=extended.create_export_job({'format':'xlsx'},db,actor)
    TaskService(db,actor).update_task(task['id'],{'expected_version':1,'title':'之后修改标题'})
    monkeypatch.setattr(extended,'DATA_DIR',root); extended._process_export_jobs(); db.expire_all()
    saved=db.get(ExportJob,job['id']); assert saved.status=='complete'
    book=load_workbook(root/'snapshots'/saved.storage_key)
    values=[c for row in book['任务明细'].values for c in row]
    assert '创建时标题' in values and '之后修改标题' not in values
    with pytest.raises(AppError) as err: extended.download_export_job(job['id'],db,principal_for_user(bob))
    assert err.value.code=='NOT_FOUND'


def test_member_summary_keeps_own_work_after_reassignment_without_task_details(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin))
    t=ext_draft(db,admin,'改派后不可见的任务标题'); t=manager.action(t['id'],'publish',{'expected_version':1})
    TaskService(db,principal_for_user(alice)).log_work(t['id'],{'work_date':'2026-12-11','minutes':75,'note':'本人实际工作'})
    manager.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'接力'})
    report=summary(db,principal_for_user(alice),{'start':'2026-12-01','end':'2027-01-01'})
    assert report['totals']['actual_minutes']==75
    assert report['tasks']==[]
    assert '改派后不可见的任务标题' not in str(report)
    assert all(w['user_id']=='alice' for w in report['worklogs'])
    db.query(ProjectMember).filter_by(project_id='project',user_id='alice').delete(); db.commit()
    assert summary(db,principal_for_user(alice),{})['totals']['actual_minutes']==0


def test_batch_export_totals_match_selected_task_range(ext_ctx):
    from task_center.services import TaskService
    from task_center.extended import _export_report
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin); manager=TaskService(db,actor)
    chosen=ext_draft(db,admin,'选中的任务'); chosen=manager.action(chosen['id'],'publish',{'expected_version':1})
    other=ext_draft(db,admin,'未选中的任务'); other=manager.action(other['id'],'publish',{'expected_version':1})
    worker=TaskService(db,principal_for_user(alice)); worker.log_work(chosen['id'],{'work_date':'2026-12-11','minutes':25}); worker.log_work(other['id'],{'work_date':'2026-12-11','minutes':100})
    report=_export_report(db,actor,{'task_ids':chosen['id']})
    assert report['totals']['effective']==1
    assert report['totals']['actual_minutes']==25
    assert report['by_member'][0]['actual_minutes']==25
    assert report['by_project'][0]['tasks']==1


def test_successful_owner_mail_test_verifies_matching_user_address(ext_ctx,monkeypatch):
    from task_center import extended
    db,admin,alice,bob,_,_=ext_ctx; admin.email_verified=False
    account=MailAccount(owner_id=admin.id,email=admin.email,smtp_host='smtp.qq.com',smtp_port=465,security='tls',secret_env='UNIT_SMTP_SECRET',team_ids=['team']); db.add(account); db.commit()
    monkeypatch.setattr(extended,'send_message',lambda *a,**kw:None)
    result=extended.test_mail_account(account.id,db,principal_for_user(admin))
    assert result['sent'] is True
    assert db.get(User,admin.id).email_verified is True


def test_weekly_snapshot_is_rechecked_after_project_access_revoked(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,alice,bob,_,_=ext_ctx; admin.role='manager'; db.commit(); actor=principal_for_user(admin)
    ext_draft(db,admin,'撤权后不得再读取的任务')
    weekly_snapshot(db,actor,'team','2026-12-07',['admin@test'],True)
    db.query(ProjectMember).filter_by(project_id='project',user_id='admin').delete(); db.commit()
    with pytest.raises(AppError) as error: weekly_snapshot(db,actor,'team','2026-12-07')
    assert error.value.code in ('FORBIDDEN','NOT_FOUND')


def test_disabled_identity_cannot_write_drafts_using_old_principal(ext_ctx):
    from task_center.integrations.assistant import persist_drafts
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team'); db.add(conv); db.commit()
    admin.active=False; db.commit()
    with pytest.raises(AppError) as error: persist_drafts(db,actor,conv,SimpleNamespace(logical_id='disabled-run'),[{'title':'必须拒绝'}])
    assert error.value.code=='FORBIDDEN'
    assert list(db.scalars(select(Task)))==[]


def test_model_partial_eof_is_error_not_success(monkeypatch):
    import httpx
    from task_center.integrations.providers import stream_provider
    monkeypatch.setenv('MODEL_TEST_SECRET','present'); original=httpx.Client
    transport=httpx.MockTransport(lambda request:httpx.Response(200,content='data: {"type":"response.output_text.delta","delta":"部分文字"}\n\n'))
    monkeypatch.setattr(httpx,'Client',lambda **kw:original(transport=transport,**kw))
    stream=stream_provider({'timeout_seconds':5},{'name':'openai','base_url':'https://example.test/v1','api_key_env':'MODEL_TEST_SECRET'},'model',[{'role':'user','content':'测试'}],tools=False)
    assert next(stream)=={'type':'text_delta','text':'部分文字'}
    with pytest.raises(AppError) as error: list(stream)
    assert error.value.code=='MODEL_STREAM_INTERRUPTED'
