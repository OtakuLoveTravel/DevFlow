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
from sqlalchemy import create_engine, select, func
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
    return TaskService(db,principal_for_user(admin)).create_task({'title':title,'project_id':'project','owner_team_id':'team','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'结果正确','deliverable':'可复现验证结果与交付说明'})


@pytest.mark.parametrize('status', ['active', 'disabled'])
def test_environment_sender_keeps_owner_and_routes_after_login_disabled(ext_ctx, monkeypatch, status):
    from task_center import extended
    from task_center.api import patch_user

    db, admin, alice, _, _, _ = ext_ctx
    monkeypatch.setenv('SMTP_HOST', 'smtp.qq.com')
    monkeypatch.setenv('SMTP_FROM', 'sender@example.org')
    monkeypatch.setenv('SMTP_PORT', '465')
    extended.initialize_from_environment()
    account = db.scalars(select(MailAccount)).one()
    account.status, account.verified_at = status, '2026-12-14'
    alice.role = 'admin'
    db.add(Team(id='unconfigured', name='未配置团队', manager_id=alice.id))
    db.commit()
    patch_user(admin.id, {'active': False}, principal_for_user(alice), db)
    if status == 'disabled':
        # 改用 SMTP_USERNAME 后仍为同一部署邮箱。原账号停用时也不能另建一份。
        monkeypatch.delenv('SMTP_FROM')
        monkeypatch.setenv('SMTP_USERNAME', ' Sender@Example.ORG ')
    extended.initialize_from_environment()
    db.expire_all()
    accounts = list(db.scalars(select(MailAccount)))
    assert len(accounts) == 1
    saved = accounts[0]
    assert (saved.id, saved.owner_id, saved.status, saved.verified_at) == (account.id, 'admin', status, '2026-12-14')
    assert db.get(Team, 'team').default_mail_account_id == saved.id
    assert db.get(Team, 'unconfigured').default_mail_account_id is None


def test_environment_sender_does_not_take_over_personal_mail_or_model_settings(ext_ctx, monkeypatch):
    from task_center import extended

    db, _, alice, _, _, _ = ext_ctx
    monkeypatch.setenv('SMTP_HOST', 'smtp.qq.com')
    monkeypatch.setenv('SMTP_FROM', 'sender@example.org')
    monkeypatch.setenv('SMTP_PORT', '465')
    monkeypatch.setenv('LLM_BASE_URL', 'https://model.example.org')
    db.add(Setting(key='model_config', value={'default_model': 'manual'}))
    db.add(MailAccount(id='personal', owner_id=alice.id, email='sender@example.org',
                       smtp_host='smtp.qq.com', encrypted_secret='private', team_ids=['team'],
                       status='active', verified_at='2026-12-14'))
    db.get(Team, 'team').default_mail_account_id = 'personal'
    db.commit()
    extended.initialize_from_environment()
    extended.initialize_from_environment()
    db.expire_all()
    accounts = list(db.scalars(select(MailAccount)))
    assert len(accounts) == 2
    deployment = next(a for a in accounts if a.id != 'personal')
    assert deployment.owner_id == 'admin' and deployment.secret_env == 'SMTP_PASSWORD'
    personal = db.get(MailAccount, 'personal')
    assert personal.owner_id == alice.id and personal.encrypted_secret == 'private' and not personal.secret_env
    assert db.get(Team, 'team').default_mail_account_id == 'personal'
    assert db.get(Setting, 'model_config').value == {'default_model': 'manual'}


def test_environment_sender_only_deduplicates_the_matching_address(ext_ctx, monkeypatch):
    from task_center import extended

    db, *_ = ext_ctx
    monkeypatch.setenv('SMTP_HOST', 'smtp.qq.com')
    monkeypatch.setenv('SMTP_PORT', '465')
    for email in ('first@example.org', 'second@example.org', ' SECOND@EXAMPLE.ORG '):
        monkeypatch.setenv('SMTP_FROM', email)
        extended.initialize_from_environment()
    accounts = list(db.scalars(select(MailAccount)))
    assert sorted(a.email for a in accounts) == ['first@example.org', 'second@example.org']
    assert db.get(MailAccount, db.get(Team, 'team').default_mail_account_id).email == 'first@example.org'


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
    assert first[0]['id']==replay[0]['id']; assert list(db.scalars(select(Task)))==[]
    assert first[0]['staged'] is True
    edited=edit_draft(first[0]['id'],{'expected_version':first[0]['version'],'patch':{'title':'人工确认标题'}},db,actor)
    newrun=SimpleNamespace(logical_id='input-two')
    result=persist_drafts(db,actor,conv,newrun,[{'task_id':first[0]['id'],'title':'模型改错标题','description':'可更新内容'}]); db.commit()
    assert result[0]['title']=='人工确认标题'
    assert result[0]['description']=='可更新内容'
    assert result[0]['status']=='staged'
    assert list(db.scalars(select(Task)))==[]
    again=persist_drafts(db,actor,conv,newrun,[{'task_id':first[0]['id'],'title':'模型改错标题','description':'可更新内容'}]); db.commit()
    assert again[0]['version']==result[0]['version']
    from task_center.integrations.staging import confirm_staged
    from task_center.integrations.records import AssistantDraft
    confirmed=confirm_staged(db,actor,db.get(AssistantDraft,result[0]['id']),result[0]['version'])['task'];db.commit()
    assert confirmed['title']=='人工确认标题' and confirmed['description']=='可更新内容' and confirmed['status']=='draft'
    assert len(list(db.scalars(select(Task))))==1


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


def test_member_summary_keeps_readonly_own_work_and_history_after_reassignment(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin))
    t=ext_draft(db,admin,'改派后不可见的任务标题'); t=manager.action(t['id'],'publish',{'expected_version':1})
    TaskService(db,principal_for_user(alice)).log_work(t['id'],{'work_date':'2026-12-11','minutes':75,'note':'本人实际工作'})
    manager.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'接力'})
    report=summary(db,principal_for_user(alice),{'start':'2026-12-01','end':'2027-01-01'})
    assert report['totals']['actual_minutes']==75
    assert [row['id'] for row in report['tasks']]==[t['id']]
    assert report['tasks'][0]['has_my_execution_history'] is True
    assert not TaskService(db,principal_for_user(alice)).can_access(db.get(Task,t['id']),write=True)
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


@pytest.mark.parametrize('revoke_project', [False, True])
def test_queued_export_survives_login_disable_but_rechecks_project_scope(ext_ctx, monkeypatch, revoke_project):
    from openpyxl import load_workbook
    from task_center import extended
    from task_center.api import patch_user
    from task_center.integrations.records import ExportJob
    from task_center.services import TaskService

    db, admin, alice, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    task = ext_draft(db, admin, '排队中的任务快照')
    TaskService(db, actor).action(task['id'], 'publish', {'expected_version': 1})
    job = extended.create_export_job({'format': 'xlsx'}, db, principal_for_user(alice))
    patch_user(alice.id, {'active': False}, actor, db)
    if revoke_project:
        db.query(ProjectMember).filter_by(user_id=alice.id, project_id='project').delete()
        db.commit()
    monkeypatch.setattr(extended, 'DATA_DIR', root)
    extended._process_export_jobs()
    db.expire_all()
    saved = db.get(ExportJob, job['id'])
    if revoke_project:
        assert saved.status == 'failed' and not saved.storage_key
    else:
        assert saved.status == 'complete', saved.error
        book = load_workbook(root / 'snapshots' / saved.storage_key)
        assert '排队中的任务快照' in [cell for row in book['任务明细'].values for cell in row]
        book.close()


def test_async_export_rejects_revoked_attachment_scope(ext_ctx,monkeypatch):
    from task_center import extended
    from task_center.models import File
    db,admin,alice,bob,_,root=ext_ctx; task=ext_draft(db,admin)
    from task_center.services import TaskService
    task=TaskService(db,principal_for_user(admin)).action(task['id'],'publish',{'expected_version':1})
    member=db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')); member.role='manager'
    source=File(id='secret-source',task_id=task['id'],kind='source',filename='机密.docx',storage_key='secret',sha256='x',size=1,shared=False,created_by=admin.id,ready=True); db.add(source); db.commit()
    actor=principal_for_user(alice); job=extended.create_export_job({'format':'xlsx'},db,actor)
    monkeypatch.setattr(extended,'DATA_DIR',root); extended._process_export_jobs(); db.expire_all()
    member=db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')); member.role='member'; db.commit()
    with pytest.raises(AppError) as error: extended.download_export_job(job['id'],db,actor)
    assert error.value.code=='EXPORT_SCOPE_CHANGED'


def test_weekly_outbox_rechecks_recipient_team_role(ext_ctx,monkeypatch):
    from task_center.extended import weekly_snapshot
    from task_center.integrations import mail
    db,admin,alice,bob,factory,_=ext_ctx; bob.role='manager'; bob.email_verified=True
    member=db.scalar(select(TeamMember).where(TeamMember.user_id==bob.id)); member.role='manager'
    account=MailAccount(owner_id=admin.id,email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']); db.add(account); db.flush(); db.get(Team,'team').default_mail_account_id=account.id; db.commit()
    ext_draft(db,admin); weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['b@test'],True)
    member.role='member'; db.commit(); sent=[]
    import task_center.core.database as database
    monkeypatch.setattr(database,'SessionLocal',factory); monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:sent.append(args[1]))
    mail.process_outbox(); db.expire_all()
    row=db.scalar(select(Notification).where(Notification.recipient=='b@test'))
    assert sent==[]
    assert row.status=='needs_attention'


def test_restore_resets_regenerable_export_cache(ext_ctx,monkeypatch):
    from task_center import extended
    from task_center.integrations.operations import create_backup,restore_backup
    db,admin,alice,bob,_,root=ext_ctx; ext_draft(db,admin); actor=principal_for_user(admin)
    job=extended.create_export_job({'format':'xlsx'},db,actor); monkeypatch.setattr(extended,'DATA_DIR',root); extended._process_export_jobs()
    backup=create_backup(db,actor); target=root/'new-volume'; restore_backup(root/'backups'/backup['storage_key'],target)
    import sqlite3
    with sqlite3.connect(target/'db'/'task-center.sqlite3') as restored:
        row=restored.execute('select status,storage_key from export_jobs where id=?',(job['id'],)).fetchone()
    assert row==('pending','')


def test_builtin_write_tools_use_durable_logical_idempotence(ext_ctx):
    from task_center.integrations.assistant import execute_tool
    from task_center.services import TaskService
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin))
    task=ext_draft(db,admin); task=manager.action(task['id'],'publish',{'expected_version':1}); worker=TaskService(db,principal_for_user(alice)); task=worker.action(task['id'],'start',{'expected_version':task['version']})
    conv=Conversation(owner_id=alice.id,project_id='project',owner_team_id='team'); db.add(conv); db.commit(); actor=principal_for_user(alice); run=SimpleNamespace(logical_id='write-input')
    db.info['defer_commit']=True
    progress={'name':'update_progress','arguments':{'task_id':task['id'],'expected_version':task['version'],'progress':80,'note':'完成主要实现'}}
    first=execute_tool(db,actor,conv,run,progress); db.commit(); second=execute_tool(db,actor,conv,run,progress); db.commit()
    assert first==second and first['progress']==80
    work={'name':'log_work','arguments':{'task_id':task['id'],'work_date':'2026-12-11','minutes':45}}
    w=execute_tool(db,actor,conv,run,work); db.commit(); assert execute_tool(db,actor,conv,run,work)==w; db.commit()
    assert db.scalar(select(func.count(WorkLog.id)))==1
    delivery={'name':'submit_result','arguments':{'task_id':task['id'],'expected_version':first['version'],'summary':'已完成并申请人工验收','worklog_ids':[w['id']]}}
    result=execute_tool(db,actor,conv,run,delivery); db.commit(); replay=execute_tool(db,actor,conv,run,delivery); db.commit()
    assert result==replay and result['status']=='pending_review'


def test_stop_closes_registered_provider_response():
    from task_center.integrations.assistant import register_response,cancel_generation
    closed=[]; response=SimpleNamespace(close=lambda:closed.append(True))
    register_response('run-active',response); cancel_generation('run-active'); register_response('run-active',None)
    assert closed==[True]


def test_model_generated_tasks_keep_authorized_source_references(ext_ctx):
    from task_center.integrations.assistant import persist_drafts
    from task_center.services import TaskService
    from task_center.models import File
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    file=File(id='conversation-source',kind='source',filename='requirements.docx',storage_key='conversation-source',sha256='x',size=1,shared=False,created_by=admin.id,ready=True); db.add(file)
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team'); db.add(conv); db.flush(); msg=Message(conversation_id=conv.id,role='user',content='生成两单',file_ids=[file.id]); db.add(msg); db.flush(); db.info['defer_commit']=True
    tasks=persist_drafts(db,actor,conv,SimpleNamespace(logical_id='sources',message_id=msg.id),[{'title':'任务一'},{'title':'任务二'}]); db.commit()
    assert list(db.scalars(select(Task)))==[]
    assert all(t['staged'] and t['source_file_ids']==[file.id] for t in tasks)
    from task_center.integrations.staging import confirm_staged
    from task_center.integrations.records import AssistantDraft
    materialized=[confirm_staged(db,actor,db.get(AssistantDraft,t['id']),t['version'])['task'] for t in tasks];db.commit()
    service=TaskService(db,actor)
    assert all([f.id for f in service.task_files(t['id'])]==[file.id] for t in materialized)
    assert all(t['status']=='draft' for t in materialized)


@pytest.mark.parametrize('provider,mode,event',[
    ('anthropic','messages','{"type":"content_block_delta","delta":{"type":"text_delta","text":"部分"}}'),
    ('openai','chat_completions','{"choices":[{"delta":{"content":"部分"},"finish_reason":null}]}'),
    ('openai','responses','{"type":"response.incomplete","response":{"status":"incomplete"}}')])
def test_all_model_modes_reject_premature_stream_end(monkeypatch,provider,mode,event):
    import httpx
    from task_center.integrations.providers import stream_provider
    original=httpx.Client; monkeypatch.setenv('MODEL_TEST_SECRET','present')
    transport=httpx.MockTransport(lambda request:httpx.Response(200,content='data: '+event+'\n\n'))
    monkeypatch.setattr(httpx,'Client',lambda **kw:original(transport=transport,**kw))
    with pytest.raises(AppError) as error: list(stream_provider({'timeout_seconds':5},{'name':provider,'api_mode':mode,'base_url':'https://example.test/v1','api_key_env':'MODEL_TEST_SECRET'},'model',[{'role':'user','content':'测试'}],tools=False))
    assert error.value.code=='MODEL_STREAM_INTERRUPTED'


def test_builtin_tools_reject_other_users_tasks_and_changed_replay(ext_ctx):
    from task_center.integrations.assistant import execute_tool
    from task_center.services import TaskService
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin))
    task=ext_draft(db,admin); task=manager.action(task['id'],'publish',{'expected_version':1})
    conv=Conversation(owner_id=bob.id,project_id='project',owner_team_id='team'); db.add(conv); db.commit()
    tool={'name':'log_work','arguments':{'task_id':task['id'],'work_date':'2026-12-11','minutes':45}}
    with pytest.raises(AppError) as error: execute_tool(db,principal_for_user(bob),conv,SimpleNamespace(logical_id='x'),tool)
    assert error.value.code=='NOT_FOUND'; db.rollback()
    conv.owner_id=alice.id; db.commit(); db.info['defer_commit']=True
    execute_tool(db,principal_for_user(alice),conv,SimpleNamespace(logical_id='x'),tool); db.commit()
    tool['arguments']['minutes']=60
    with pytest.raises(AppError) as error: execute_tool(db,principal_for_user(alice),conv,SimpleNamespace(logical_id='x'),tool)
    assert error.value.code=='IDEMPOTENCY_KEY_REUSED'
    assert db.scalar(select(func.sum(WorkLog.minutes)))==45


def test_project_actual_minutes_use_original_worklog_project(ext_ctx):
    from task_center.integrations.reporting import summary
    from task_center.services import TaskService
    db,admin,alice,bob,_,_=ext_ctx; t=ext_draft(db,admin); manager=TaskService(db,principal_for_user(admin)); t=manager.action(t['id'],'publish',{'expected_version':1})
    TaskService(db,principal_for_user(alice)).log_work(t['id'],{'work_date':'2026-12-11','minutes':95})
    manager.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'接力'})
    report=summary(db,principal_for_user(admin),{'start':'2026-12-01','end':'2027-01-01'})
    assert report['by_project'][0]['actual_minutes']==95
    own=summary(db,principal_for_user(alice),{})
    assert own['by_project'][0]['actual_minutes']==95
    assert own['by_project'][0]['tasks']==1


def test_weekly_export_uses_fixed_snapshot_and_requires_existing_snapshot(ext_ctx):
    from task_center.extended import export_weekly,weekly_snapshot
    from openpyxl import load_workbook
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    with pytest.raises(AppError) as error: export_weekly('team','2026-12-07','xlsx',db,actor)
    assert error.value.code=='SNAPSHOT_NOT_FOUND'
    original=ext_draft(db,admin,'快照原始内容');db.get(Task,original['id']).created_at='2026-12-10T00:00:00+00:00';db.commit();weekly_snapshot(db,actor,'team','2026-12-07',['admin@test'],True)
    ext_draft(db,admin,'快照后新增内容')
    response=export_weekly('team','2026-12-07','xlsx',db,actor)
    workbook=load_workbook(BytesIO(response.body)); values=[str(cell) for row in workbook['任务明细'].values for cell in row]
    assert '快照原始内容' in values and '快照后新增内容' not in values
    word=export_weekly('team','2026-12-07','docx',db,actor)
    assert word.body.startswith(b'PK')


def test_weekly_snapshot_rejects_revoked_attachment_and_field_scope(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.services import TaskService
    from task_center.models import File
    db,admin,alice,bob,_,_=ext_ctx; admin.role='manager'; db.commit(); actor=principal_for_user(admin); svc=TaskService(db,actor)
    t=ext_draft(db,admin); t=svc.update_task(t['id'],{'expected_version':1,'assignee_id':admin.id}); t=svc.action(t['id'],'publish',{'expected_version':t['version']})
    db.add(File(id='private-weekly-source',task_id=t['id'],kind='source',filename='private.docx',storage_key='private-weekly-source',size=1,sha256='x',shared=False,created_by=admin.id,ready=True)); db.commit()
    weekly_snapshot(db,actor,'team','2026-12-07',['admin@test'],True)
    db.scalar(select(ProjectMember).where(ProjectMember.user_id==admin.id)).role='member'; db.scalar(select(TeamMember).where(TeamMember.user_id==admin.id)).role='member'; db.commit()
    assert TaskService(db,actor).get_task(t['id'])['id']==t['id']
    with pytest.raises(AppError) as error: weekly_snapshot(db,actor,'team','2026-12-07')
    assert error.value.code=='SNAPSHOT_SCOPE_CHANGED'


def test_narrow_project_supervisor_cannot_fix_incomplete_team_snapshot(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.integrations.records import ReportSnapshot
    db,admin,alice,bob,_,_=ext_ctx; admin.role='manager'; db.add(Project(id='other-project',name='未授权同队项目')); db.flush(); db.add(ProjectTeam(project_id='other-project',team_id='team')); db.commit()
    with pytest.raises(AppError) as error: weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True)
    assert error.value.code=='SNAPSHOT_SCOPE_INCOMPLETE'
    assert db.scalar(select(func.count(ReportSnapshot.id)))==0


@pytest.mark.parametrize('reference',[{'secret_env':'DEPLOY_SMTP_SECRET'},{'secret_file':'/run/secrets/private'},{'oauth_client_secret_env':'DEPLOY_OAUTH_CLIENT'}])
def test_nonadmin_cannot_reference_deployment_mail_credentials(ext_ctx,reference):
    from task_center.extended import _mail_values
    db,admin,alice,bob,_,_=ext_ctx; alice.role='manager'; db.commit()
    with pytest.raises(AppError) as error: _mail_values(db,principal_for_user(alice),reference)
    assert error.value.code=='FORBIDDEN'


def test_sensitive_policy_requires_exact_project_provider_grant(ext_ctx):
    from task_center.integrations.assistant import _context
    from task_center.models import File
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    file=File(id='sensitive-material',kind='source',filename='sensitive.docx',storage_key='sensitive-material',size=1,sha256='x',text='敏感材料',shared=False,sensitive=True,created_by=admin.id,ready=True,parse_status='parsed'); db.add(file)
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team'); db.add(conv); db.flush(); msg=Message(conversation_id=conv.id,role='user',content='分析',file_ids=[file.id]); db.add(msg); db.flush()
    setting=Setting(key='model_config',value={'allow_sensitive':True,'sensitive_grants':[]}); db.add(setting); db.commit(); run=SimpleNamespace(message_id=msg.id,provider='openai')
    with pytest.raises(AppError) as error: _context(db,actor,conv,run)
    assert error.value.code=='SENSITIVE_FILE_FORBIDDEN'
    setting.value={'allow_sensitive':True,'sensitive_grants':[{'project_id':'project','provider':'anthropic'}]}; db.commit()
    with pytest.raises(AppError): _context(db,actor,conv,run)
    setting.value={'allow_sensitive':True,'sensitive_grants':[{'project_id':'project','provider':'openai'}]}; db.commit()
    assert any('敏感材料' in entry.get('content','') for entry in _context(db,actor,conv,run))


def test_worklog_visibility_uses_task_management_not_global_role(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.reporting import summary
    db,admin,alice,bob,_,_=ext_ctx; manager=TaskService(db,principal_for_user(admin))
    task=ext_draft(db,admin); task=manager.action(task['id'],'publish',{'expected_version':1})
    TaskService(db,principal_for_user(alice)).log_work(task['id'],{'work_date':'2026-12-11','minutes':30,'note':'原成员私有工时备注'})
    manager.action(task['id'],'reassign',{'expected_version':task['version'],'assignee_id':'bob','reason':'协作'})
    TaskService(db,principal_for_user(bob)).log_work(task['id'],{'work_date':'2026-12-11','minutes':10})
    bob.role='manager'; db.commit()
    report=summary(db,principal_for_user(bob),{})
    assert report['totals']['actual_minutes']==10
    assert '原成员私有工时备注' not in str(report)
    assert not any(event['action']=='worklog' and event['actor_id']=='alice' for event in report['tasks'][0]['events'])
    bob.role='member'; db.scalar(select(ProjectMember).where(ProjectMember.user_id==bob.id)).role='manager'; db.commit()
    assert summary(db,principal_for_user(bob),{})['totals']['actual_minutes']==40


def test_task_outbox_stops_after_recipient_leaves_project(ext_ctx,monkeypatch):
    from task_center.integrations import mail
    from task_center.services import TaskService
    db,admin,alice,bob,factory,_=ext_ctx
    account=MailAccount(owner_id=admin.id,email='sender@test',smtp_host='smtp.qq.com',status='active',verified_at='2026-12-11',team_ids=['team']); db.add(account); db.flush(); db.get(Team,'team').default_mail_account_id=account.id; db.commit()
    task=ext_draft(db,admin); TaskService(db,principal_for_user(admin)).action(task['id'],'publish',{'expected_version':1})
    db.query(ProjectMember).filter_by(project_id='project',user_id='alice').delete(); db.commit(); sent=[]
    import task_center.core.database as database
    monkeypatch.setattr(database,'SessionLocal',factory); monkeypatch.setattr(mail,'send_message',lambda *args, **kwargs:sent.append(args[1]))
    mail.process_outbox(); db.expire_all()
    assert sent==[]
    assert db.scalar(select(Notification).where(Notification.task_id==task['id'])).status=='needs_attention'


def test_weekly_member_classification_uses_beijing_acceptance_date(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,alice,bob,_,_=ext_ctx; t=ext_draft(db,admin); task=db.get(Task,t['id']); task.status='accepted'; task.accepted_at='2026-12-06T16:30:00+00:00'; db.commit()
    report=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07')
    member=next(m for m in report['members'] if m['user_id']==alice.id)
    assert [x['id'] for x in member['accepted']]==[t['id']]


def test_sensitive_policy_is_rechecked_after_grant_revocation(ext_ctx):
    from task_center.integrations.assistant import validate_external_files
    from task_center.models import File
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin)
    f=File(id='policy-changing',kind='source',filename='sensitive.txt',storage_key='policy-changing',size=1,sha256='x',sensitive=True,created_by=admin.id,ready=True); db.add(f)
    conv=Conversation(owner_id=admin.id,project_id='project',owner_team_id='team'); db.add(conv); db.flush(); msg=Message(conversation_id=conv.id,role='user',content='分析',file_ids=[f.id]); db.add(msg); db.flush()
    row=Setting(key='model_config',value={'allow_sensitive':True,'sensitive_grants':[{'project_id':'project','provider':'openai'}],'allowed_hosts':['approved.test']}); db.add(row); db.commit(); run=SimpleNamespace(message_id=msg.id)
    validate_external_files(db,actor,conv,run,'openai','https://approved.test/v1')
    row.value={'allow_sensitive':True,'sensitive_grants':[],'allowed_hosts':['approved.test']}; db.commit()
    with pytest.raises(AppError) as error: validate_external_files(db,actor,conv,run,'openai','https://approved.test/v1')
    assert error.value.code=='SENSITIVE_FILE_FORBIDDEN'


def test_same_scope_team_supervisor_can_read_admin_snapshot(ext_ctx):
    from task_center.extended import weekly_snapshot
    db,admin,alice,bob,_,_=ext_ctx; ext_draft(db,admin)
    original=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',['admin@test'],True)
    bob.role='manager'; db.scalar(select(TeamMember).where(TeamMember.user_id==bob.id)).role='manager'; db.scalar(select(ProjectMember).where(ProjectMember.user_id==bob.id)).role='manager'; db.commit()
    result=weekly_snapshot(db,principal_for_user(bob),'team','2026-12-07')
    assert result['snapshot_id']==original['snapshot_id']
    assert len(result['tasks'])==1


def test_reassign_notice_to_former_owner_requires_current_project_access(ext_ctx,monkeypatch):
    from task_center.services import TaskService
    from task_center.integrations import mail
    from task_center.integrations.records import Notification
    db,admin,alice,bob,factory,_=ext_ctx
    t=ext_draft(db,admin); manager=TaskService(db,principal_for_user(admin)); t=manager.action(t['id'],'publish',{'expected_version':1})
    db.query(Notification).delete(); t=manager.action(t['id'],'reassign',{'expected_version':t['version'],'assignee_id':'bob','reason':'接力'})
    note=db.scalar(select(Notification).where(Notification.recipient_user_id=='alice'))
    mail.check_recipient_scope(db,note,alice)
    db.query(ProjectMember).filter_by(project_id='project',user_id='alice').delete(); db.commit()
    with pytest.raises(AppError) as error: mail.check_recipient_scope(db,note,alice)
    assert error.value.code=='MAIL_RECIPIENT_SCOPE_CHANGED'


def test_builtin_read_tool_cannot_cross_conversation_project(ext_ctx):
    from task_center.integrations.assistant import execute_tool
    db,admin,alice,bob,_,_=ext_ctx; t=ext_draft(db,admin)
    db.add(Project(id='second-project',name='其他项目')); db.add(Conversation(id='other-conv',owner_id=admin.id,project_id='second-project',owner_team_id='team')); db.commit()
    with pytest.raises(AppError) as error: execute_tool(db,principal_for_user(admin),db.get(Conversation,'other-conv'),SimpleNamespace(logical_id='cross-read'),{'name':'get_task','arguments':{'task_id':t['id']}})
    assert error.value.code=='FORBIDDEN'


def test_export_keeps_all_rescheduled_plan_dates(ext_ctx):
    from task_center.services import TaskService
    from task_center.integrations.reporting import summary,build_excel
    from openpyxl import load_workbook
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin); svc=TaskService(db,actor)
    t=ext_draft(db,admin); t=svc.update_task(t['id'],{'expected_version':1,'test_date':'2026-12-15','review_date':'2026-12-16','release_date':'2026-12-17'}); t=svc.action(t['id'],'publish',{'expected_version':t['version']}); svc.action(t['id'],'reschedule',{'expected_version':t['version'],'release_date':'2026-12-20','reason':'延后上线'})
    report=summary(db,actor,{}); book=load_workbook(BytesIO(build_excel(report))); values=list(book['计划变更'].values)
    assert values[0][4:7]==('预计测试','预计验收','预计上线')
    assert values[1][4:7]==('2026-12-15','2026-12-16','2026-12-17')
    assert values[2][4:7]==('2026-12-15','2026-12-16','2026-12-20')


def test_sensitive_material_requires_all_original_project_grants(ext_ctx):
    from task_center.integrations.assistant import validate_external_files
    from task_center.models import File,TaskFile
    from task_center.services import TaskService
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin); svc=TaskService(db,actor)
    task_a=ext_draft(db,admin,'A项目原始来源')
    for pid in ('project-b','project-c'):
        db.add(Project(id=pid,name=pid)); db.flush(); db.add(ProjectTeam(project_id=pid,team_id='team')); db.add(ProjectMember(project_id=pid,user_id=admin.id,role='manager'))
    db.commit(); task_c=svc.create_task({'title':'C项目关联来源','project_id':'project-c','owner_team_id':'team'})
    f=File(id='multi-project-sensitive',task_id=task_a['id'],kind='source',filename='sensitive.txt',storage_key='multi-project-sensitive',size=1,sha256='x',sensitive=True,created_by=admin.id,ready=True); db.add(f); db.flush(); db.add(TaskFile(task_id=task_c['id'],file_id=f.id,shared=False))
    conv=Conversation(owner_id=admin.id,project_id='project-b',owner_team_id='team'); db.add(conv); db.flush(); msg=Message(conversation_id=conv.id,role='user',content='不能借B的批准外发A/C原文',file_ids=[f.id]); db.add(msg); db.flush()
    setting=Setting(key='model_config',value={'allow_sensitive':True,'sensitive_grants':[{'project_id':'project-b','provider':'openai'}]}); db.add(setting); db.commit(); run=SimpleNamespace(message_id=msg.id)
    with pytest.raises(AppError) as error: validate_external_files(db,actor,conv,run,'openai')
    assert error.value.code=='SENSITIVE_FILE_FORBIDDEN'
    setting.value={'allow_sensitive':True,'sensitive_grants':[{'project_id':pid,'provider':'openai'} for pid in ('project','project-b')]}; db.commit()
    with pytest.raises(AppError): validate_external_files(db,actor,conv,run,'openai')
    setting.value={'allow_sensitive':True,'sensitive_grants':[{'project_id':pid,'provider':'openai'} for pid in ('project','project-b','project-c')]}; db.commit()
    validate_external_files(db,actor,conv,run,'openai')


def test_standalone_draft_metadata_does_not_require_fake_conversation(ext_ctx):
    from task_center.services import TaskService
    from task_center.extended import edit_draft,publish_drafts
    db,admin,alice,bob,_,_=ext_ctx; actor=principal_for_user(admin); service=TaskService(db,actor)
    task=ext_draft(db,admin,'独立草稿')
    task=service.update_task(task['id'],{'expected_version':task['version'],'title':'独立草稿人工确认'})
    meta=db.scalar(select(DraftMeta).where(DraftMeta.task_id==task['id']))
    assert meta is not None and meta.conversation_id is None
    changed=edit_draft(meta.id,{'expected_version':task['version'],'patch':{'description':'无需伪造会话的编辑'}},db,actor)
    assert changed['description']=='无需伪造会话的编辑'
    published=publish_drafts({'task_ids':[task['id']],'versions':{task['id']:changed['version']}},db,actor)
    assert published[0]['ok'] is True and published[0]['task']['status']=='todo'
    assert db.scalar(select(func.count(Conversation.id)))==0
    with pytest.raises(AppError) as error: edit_draft(meta.id,{'expected_version':published[0]['task']['version'],'patch':{'title':'越权'}},db,principal_for_user(bob))
    assert error.value.code=='NOT_FOUND'
