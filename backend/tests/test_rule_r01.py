"""普通前置沿用直接状态，明确跟随本轮的关系保留来源。"""
from pathlib import Path
import pytest
from sqlalchemy import select, create_engine, inspect
from alembic import command
from alembic.config import Config

from task_center.models import Task, TaskDependency, TaskEvent
from task_center.workbench import _blocked_dependencies
from test_api import api_ctx
from test_codex_relay import chain, client, paired
from test_mcp import mcp_db, published_task
from test_plugin_workbench import BASE, board, intent, key, login as browser_login, web
from test_stage_dispatch import transfer, finish_own, finished
from test_ticket_workflow import TASKS, action, draft


def linked(c, parent, strict=True, **kw):
    body = dict(acceptor_id='admin', dependency_ids=[parent['id']], **kw)
    if strict:
        body['strict_dependency_ids'] = [parent['id']]
    return action(c, draft(c, **body).json(), 'publish')


def retrieve(c, row):
    return c.get(TASKS+'/'+row['id']).json()


def test_ordinary_warning_and_current_round_only(api_ctx):
    c, login, factory, _ = api_ctx
    req, delivery = finished(c,login,'requirement')
    login('alice')
    dev = finish_own(c,transfer(c,req,'development').json()['ticket'])
    login('admin')
    info = action(c,draft(c,related_task_id=dev['id']).json(),'publish')
    normal = linked(c,dev,False)
    strict = linked(c,dev)
    running = action(c,linked(c,dev),'start')
    sent = action(c,action(c,linked(c,dev),'start'),'submit',summary='批量列序 v1')
    returned = action(c,req,'return_accepted',delivery_id=delivery['id'],reason='客户列序变更')
    assert not retrieve(c,info)['dependency_blocked']
    assert retrieve(c,normal)['dependency_round_changed'] and not retrieve(c,normal)['dependency_blocked']
    assert action(c,normal,'start')['status']=='in_progress'
    for task, op in ((strict,'start'),(running,'submit'),(sent,'accept')):
        row = retrieve(c,task)
        assert row['dependency_round_blocked'] and op not in row['allowed_actions']
        response = c.post(f"{TASKS}/{task['id']}/{op}",json={
            'expected_version':task['version'], 'summary':'误用旧版', 'round_evidence_confirmed':True})
        assert response.status_code == 409 and response.json()['code']=='DEPENDENCY_BLOCKED'
    assert 'submit_own' not in retrieve(c,strict)['allowed_actions']
    with factory() as db:
        assert _blocked_dependencies(db,[strict['id'],normal['id']]) == {strict['id']}
    login('alice')
    assert c.post(f"{TASKS}/{strict['id']}/submit-own",json={
        'expected_version':strict['version'],'request_id':'old-round-submit','summary':'旧版'}).status_code == 409
    newer = action(c,returned,'submit',summary='新需求')
    login('admin')
    fresh = action(c,newer,'accept')
    assert retrieve(c,strict)['dependency_round_blocked']
    assert transfer(c,fresh,'development').json()['ticket']['id']!=dev['id']


def test_first_acceptance_binds_once_and_reapproval_cannot_revive(api_ctx):
    c, login, factory, _ = api_ctx
    env, _ = finished(c,login,'development')
    parent = action(c,draft(c,acceptor_id='admin').json(),'publish')
    strict = linked(c,parent)
    other = action(c,draft(c,acceptor_id='admin',dependency_ids=[parent['id'],env['id']]).json(),'publish')
    assert strict['dependency_blocked']
    parent = action(c,action(c,action(c,parent,'start'),'submit',summary='单次与批量 v1'),'accept')
    assert not retrieve(c,strict)['dependency_blocked']
    assert not retrieve(c,other)['dependency_blocked']
    latest = c.get(TASKS+'/'+parent['id']+'/deliveries').json()[0]
    returned = action(c,parent,'return_accepted',delivery_id=latest['id'],reason='重新核对')
    assert all(retrieve(c,x)['dependency_blocked'] for x in [strict,other])
    assert c.post(TASKS+'/'+other['id']+'/start',json={'expected_version':other['version']}).status_code==409
    action(c,action(c,returned,'submit',summary='v2'),'accept')
    assert retrieve(c,strict)['dependency_round_blocked'] and not retrieve(c,other)['dependency_blocked']
    assert action(c,other,'start')['status']=='in_progress'


def test_human_checks_evidence_on_every_delivery(api_ctx):
    c, login, factory, _ = api_ctx
    dev,_ = finished(c,login,'development')
    child=linked(c,dev)
    sent=action(c,action(c,child,'start'),'submit',summary='v1 单次正确，批量错误')
    revise=action(c,sent,'reject',reason='列序错误')
    sent=action(c,revise,'submit',summary='v2 仅批量，单次沿用 v1')
    for flag in [False,'true',1]:
        reply=c.post(f"{TASKS}/{sent['id']}/accept",json={
            'expected_version':sent['version'],'round_evidence_confirmed':flag})
        assert reply.status_code==409 and reply.json()['code']=='ROUND_EVIDENCE_REQUIRED'
    revise=action(c,sent,'reject',reason='补齐本版单次样表')
    sent=action(c,revise,'submit',summary='v3 单次和批量两份同版样表齐全')
    assert action(c,sent,'accept',round_evidence_confirmed=True)['status']=='accepted'
    with factory() as db:
        event=db.scalar(select(TaskEvent).where(TaskEvent.task_id==sent['id'],TaskEvent.action=='accept'))
        assert event.details['round_evidence_confirmed'] is True


def test_hidden_round_and_manager_confirmation(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    private = action(c,draft(c,title='保密的演示',assignee_id='bob',acceptor_id='admin').json(),'publish')
    row=draft(c,dependency_ids=[private['id']],strict_dependency_ids=[private['id']],
              owner_ids=['alice'],acceptor_id='admin').json()
    login('alice')
    shown=retrieve(c,row)
    assert private['id'] not in str(shown) and '保密的演示' not in str(shown)
    assert shown['has_strict_dependencies'] and 'publish' not in shown['allowed_actions']
    edited=c.patch(TASKS+'/'+row['id'],json={'expected_version':row['version'],'title':'交接',
                   'dependency_ids':[],'strict_dependency_ids':[]}).json()
    assert edited['has_strict_dependencies']
    assert c.post(TASKS+'/'+row['id']+'/publish',json={'expected_version':edited['version']}).status_code==403
    login('admin')
    assert action(c,edited,'publish')['strict_dependency_ids']==[private['id']]


def test_stale_chain_keeps_history_and_blocks_new_delivery(api_ctx):
    c, login, factory, _ = api_ctx
    source, delivery = finished(c,login,'development')
    mid = linked(c, source)
    mid = action(c,action(c,action(c,mid,'start'),'submit',summary='中间产物'),'accept',
                 round_evidence_confirmed=True)
    strict, simple = linked(c,mid), linked(c,mid,False)
    issued = transfer(c,mid,'test').json()['ticket']
    action(c,source,'return_accepted',delivery_id=delivery['id'],reason='更换开发基线')
    assert retrieve(c,mid)['status']=='accepted'
    assert retrieve(c,issued)['stage_stale']
    assert 'progress' not in retrieve(c, issued)['allowed_actions']
    attempt = c.post(TASKS+'/'+issued['id']+'/progress', json={'expected_version':issued['version'], 'progress':67})
    assert attempt.status_code == 409 and attempt.json()['code'] == 'DEPENDENCY_BLOCKED'
    assert c.post(TASKS+'/'+issued['id']+'/start',json={'expected_version':issued['version']}).status_code==409
    assert retrieve(c,strict)['dependency_round_blocked']
    assert retrieve(c,simple)['dependency_round_changed'] and not retrieve(c,simple)['dependency_blocked']
    assert transfer(c,mid,'test').status_code == 409
    with factory() as db:
        assert db.get(Task,mid['id']).accepted_at == mid['accepted_at']


@pytest.mark.parametrize('strict', [True, False])
def test_live_lease_after_return(mcp_db, strict):
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.services import TaskService

    def act(service, task, operation, **kw):
        return service.action(task['id'], operation, dict(expected_version=task['version'], **kw))

    token = mcp_db['token']
    parent = published_task(mcp_db, title='来源')
    with mcp_db['factory']() as db:
        worker, manager = TaskService(db, mcp_db['alice']), TaskService(db, mcp_db['admin'])
        sent = act(worker, act(worker, parent, 'start'), 'submit', summary='核对')
        source = act(manager, sent, 'accept')
        delivery = manager.list_deliveries(source['id'])[0]
        draft_row = manager.create_task(dict(
            title='同轮样表', type='development', project_id='p1', owner_team_id='team1',
            assignee_id='alice', acceptor_id='admin', dependency_ids=[parent['id']],
            strict_dependency_ids=[parent['id']] if strict else [],
            acceptance_criteria='核对样表', deliverable='复核清单', due_date='2027-01-05'))
        task = act(worker, act(manager, draft_row, 'publish'), 'set_ai_execution',
                   ai_execution_confirmed=True, ai_instructions='核验同版样表和列序并反馈')
    key = task['id']
    claim = dispatch(token, 'claim_task', dict(request_id='claim', task_id=key,
                                              expected_version=task['version']))['data']
    with mcp_db['factory']() as db:
        act(TaskService(db, mcp_db['admin']), source, 'return_accepted',
            delivery_id=delivery['id'], reason='更换样表')
    lease = dict(task_id=key, lease_id=claim['lease_id'])
    renew = dict(request_id='renew', **lease, lease_version=claim['lease_version'])
    progress = dict(request_id='progress', **lease, expected_version=claim['version'], progress=67)
    info = dispatch(token, 'get_task', {'task_id': key})['data']
    assert info['dependency_blocked'] and 'release_claim' in info['allowed_actions']
    if strict:
        for name, data in [('renew_claim', renew), ('update_progress', progress),
                           ('submit_result', dict(request_id='finish', **lease,
                            expected_version=claim['version'], summary='完成'))]:
            with pytest.raises(AppError) as error:
                dispatch(token, name, data)
            assert error.value.code == 'DEPENDENCY_BLOCKED'
            assert name not in info['allowed_actions']
        version = claim['lease_version']
        from task_center.devices import timestamp
        binding = dispatch(token, 'get_execution_status', {'task_id':key})['data']['binding']
        step = dict(**lease, **binding, expected_version=claim['version'], step_id='test',
                    summary='准备停止', occurred_at=timestamp())
        with pytest.raises(AppError) as error:
            dispatch(token, 'report_step_event', dict(**step, request_id='running', kind='running'))
        assert error.value.code == 'DEPENDENCY_BLOCKED'
        assert dispatch(token, 'report_step_event', dict(**step, request_id='stop', kind='stopped'))['ok']
    else:
        version = dispatch(token, 'renew_claim', renew)['data']['lease_version']
        dispatch(token, 'update_progress', progress)
    assert not dispatch(token, 'release_claim', dict(request_id='release', **lease,
                                                      lease_version=version))['data']['active']
    with mcp_db['factory']() as db:
        worker = TaskService(db, mcp_db['alice'])
        row = worker.get_task(key)
        assert row['progress'] == (info['progress'] if strict else 67)
        revoked = act(worker, row, 'set_ai_execution', ai_execution_confirmed=False)
        if strict:
            assert not {'progress', 'set_ai_execution'}.intersection(revoked['allowed_actions'])
            for op, body in [('set_ai_execution', dict(ai_execution_confirmed=True, ai_instructions='重新核对')),
                             ('progress', dict(progress=67))]:
                with pytest.raises(AppError) as error:
                    act(worker, revoked, op, **body)
                assert error.value.code == 'DEPENDENCY_BLOCKED'
            assert worker.get_task(key)['version'] == revoked['version']


def test_mcp_cannot_reclaim_previous_round(mcp_db):
    from task_center.core.errors import AppError
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.services import TaskService
    from test_devices import call
    task = published_task(mcp_db,title='设备复核本版样表')
    parent = published_task(mcp_db,title='来源')
    with mcp_db['factory']() as db:
        started = TaskService(db,mcp_db['alice']).action(task['id'],'start',{'expected_version': task['version']})
        source = db.get(Task,parent['id'])
        source.status,source.accepted_at = 'accepted','2026-12-28T03:00:00+00:00'
        db.add(TaskDependency(task_id=task['id'],depends_on_id=source.id,source_round='2026-12-27T03:00:00+00:00'))
        db.commit()
    info=dispatch(mcp_db['token'],'get_task',{'task_id':task['id']})['data']
    assert 'claim_task' not in info['allowed_actions']
    with pytest.raises(AppError) as error:
        call(mcp_db['token'],'claim_task',expected_version=started['version'],task_id=task['id'])
    assert error.value.code == 'DEPENDENCY_BLOCKED'


def test_expired_round_cannot_queue_or_extend_device_request(mcp_db):
    from task_center.core.errors import AppError
    from task_center.devices import RunRequest, request_run, timestamp
    from test_devices import register
    device = register(mcp_db['token'])
    parent = published_task(mcp_db,title='待确认的前置')
    normal = published_task(mcp_db,title='普通预排',dependency_ids=[parent['id']])
    pending = published_task(mcp_db,title='先预排后退回')
    late = published_task(mcp_db,title='退回以后派单')
    def request(row):
        with mcp_db['factory']() as db:
            return request_run(row['id'],dict(device_id=device['id'],expected_version=row['version'],
                               request_id='device-'+row['id']),db,mcp_db['alice'])
    first, waiting = request(pending), request(normal)
    soon = timestamp(60)
    with mcp_db['factory']() as db:
        for item in (pending,late):
            db.add(TaskDependency(task_id=item['id'],depends_on_id=parent['id'],
                                  source_round='2026-12-27T03:00:00+00:00'))
        for item in (first,waiting):
            db.get(RunRequest,item['id']).expires_at=soon
        db.commit()
    register(mcp_db['token'])
    assert request(pending)['id']==first['id']
    with mcp_db['factory']() as db:
        assert db.get(RunRequest,waiting['id']).expires_at>soon
        assert db.get(RunRequest,first['id']).expires_at==soon
    with pytest.raises(AppError) as error:
        request(late)
    assert error.value.code=='DEPENDENCY_BLOCKED'
    with mcp_db['factory']() as db:
        assert not db.scalar(select(RunRequest).filter_by(task_id=late['id']))


def test_relay_confirmation_rechecks_stage_round(mcp_db, client, chain):
    from task_center.models import TaskLink
    _, headers, _, task, _, path, _, status, _ = chain
    source=published_task(mcp_db,title='测试来源已退回')
    with mcp_db['factory']() as db:
        db.add(TaskLink(task_id=task['id'],source_task_id=source['id'],stage='test',
                        source_round='2026-12-27T03:00:00+00:00'))
        db.commit()
    reply=client.post(path+'/confirm',headers=headers,json={'max_handoffs':1,'duration_minutes':30})
    assert reply.status_code==409 and status()['state']!='authorized'


def test_plugin_intent_must_confirm_matching_evidence(web,mcp_db):
    from task_center.services import TaskService
    source=published_task(mcp_db,title='来源')
    task=published_task(mcp_db,acceptor_id='alice')
    token=key(mcp_db)
    with mcp_db['factory']() as db:
        parent=db.get(Task,source['id'])
        parent.status,parent.accepted_at='accepted','2026-12-29T03:00:00+00:00'
        db.add(TaskDependency(task_id=task['id'],depends_on_id=parent.id,source_round=parent.accepted_at))
        db.commit()
        service=TaskService(db,mcp_db['alice'])
        started=service.action(task['id'],'start',{'expected_version':task['version']})
        service.action(task['id'],'submit',{'expected_version':started['version'],'summary':'已提交本版证据'})
    row,=board(token,view='review')['items']
    link=intent(token,row,'accept',delivery_id=row['delivery_id'])
    headers=browser_login(web)
    path=BASE+'/intents/'+link['id']
    assert web.get(path).json()['task']['has_strict_dependencies']
    assert web.post(path+'/confirm',headers=headers,json={}).status_code==409
    assert web.post(path+'/confirm',headers=headers,json={'round_evidence_confirmed':True}).status_code==200


def test_first_round_recorded_even_when_child_is_in_recycle_bin(api_ctx):
    c,login,factory,_=api_ctx
    login('admin')
    parent=action(c,draft(c,acceptor_id='admin',owner_ids=['bob']).json(),'publish')
    login('bob')
    draft_row=draft(c,assignee_id='alice',acceptor_id='admin',dependency_ids=[parent['id']],
                    strict_dependency_ids=[parent['id']]).json()
    login('admin')
    child=action(c,draft_row,'publish')
    c.patch('/api/v1/users/bob',json={'role':'viewer'})
    login('bob')
    removed=action(c,child,'discard_task')
    login('admin')
    parent=action(c,action(c,action(c,parent,'start'),'submit',summary='v1'),'accept')
    with factory() as db:
        assert db.scalar(select(TaskDependency).filter_by(task_id=child['id'])).source_round==parent['accepted_at']
    restored=action(c,removed,'restore_task')
    assert not restored['dependency_blocked']


def test_round_migration_upgrade_and_downgrade(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/rule.sqlite3')
    command.upgrade(cfg,'0044')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    def columns():
        return {r['name'] for r in inspect(engine).get_columns('task_dependencies')}
    before=columns()
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role) VALUES ('u','u@test','保留','x','member')")
        conn.exec_driver_sql("INSERT INTO teams (id,name,manager_id) VALUES ('t','团队','u')")
        conn.exec_driver_sql("INSERT INTO projects (id,name) VALUES ('p','项目')")
        for ident in ('before','after'):
            conn.exec_driver_sql("INSERT INTO tasks (id,number,title,project_id,owner_team_id,created_by,status,fields)"
                                 " VALUES (?,?,?,'p','t','u','todo','{}')",(ident,ident,ident))
        conn.exec_driver_sql("INSERT INTO task_dependencies(id,task_id,depends_on_id) VALUES ('d','after','before')")
    command.upgrade(cfg,'0045')
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT task_id,depends_on_id,source_round FROM task_dependencies').all()==[
            ('after','before',None)]
        assert not conn.exec_driver_sql('PRAGMA foreign_key_check').all()
    assert columns()==before|{'source_round'}
    command.downgrade(cfg,'0044')
    assert columns()==before
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT * FROM task_dependencies').all()==[('d','after','before')]
    engine.dispose()
