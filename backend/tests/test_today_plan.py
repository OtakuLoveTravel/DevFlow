from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import authenticate
from task_center.feature02 import execute, router
from task_center.main import app
from task_center.services import TaskService
from test_mcp import mcp_db, published_task
from test_plugin_pairing import login


@pytest.fixture
def web(mcp_db):
    test = FastAPI()
    test.include_router(router)
    @test.exception_handler(AppError)
    async def error(request, exc):
        return JSONResponse({'code': exc.code}, status_code=exc.status)
    client = TestClient(app)
    headers = login(client)
    c = TestClient(test, base_url='http://testserver/api/v1/today/')
    c.cookies.update(client.cookies)
    c.headers.update(headers)
    return c


def capture(c, key='first'):
    r = c.post('capture', json=dict(text='private-marker', request_id=key))
    assert r.status_code == 200, r.text
    return r.json()['note_id']


def test_private_capture_and_replay(web, mcp_db):
    note = capture(web)
    assert capture(web) == note
    assert web.post('capture', json=dict(request_id='first', text='changed')).status_code == 409
    assert web.post('capture', headers={'x-csrf-token':'bad'}, json={}).status_code == 403
    assert 'private-marker' in web.get('export').text
    with mcp_db['factory']() as db:
        assert not TaskService(db, mcp_db['admin']).list_tasks({'q':'private-marker'})
        credential, actor = authenticate(db, mcp_db['token'])
        with pytest.raises(AppError):
            execute(db, credential, actor, 'get_today_plan', {})
    for user in ['bob','admin']:
        c = TestClient(app)
        response = c.post('/api/v1/auth/login',json={'email':user+'@test.local',
                          'password':'Admin123!' if user=='admin' else 'Member123!'})
        web.cookies.clear()
        web.cookies.update(c.cookies)
        web.headers.update({'x-csrf-token':response.json()['csrf_token']})
        for path in ['plan','export']:
            r = web.get(path)
            assert r.status_code == 200 and note not in r.text and 'private-marker' not in r.text
        assert web.post('note', json={'request_id':'unauthorized','note_id':note,'version':1,'done':True}).status_code == 404


def test_focus_carry_wait_and_version(web):
    ids = [capture(web,str(n)) for n in range(4)]
    response = web.get('plan')
    assert response.headers['cache-control'] == 'no-store'
    plan = response.json()
    assert plan['active_count'] == 4 and plan['overloaded'] is True
    day = date.fromisoformat(plan['day'])
    tomorrow = (day+timedelta(days=1)).isoformat()
    assert len(web.get('plan',params={'day':tomorrow}).json()['notes']) == 4
    payload = dict(request_id='order',day=plan['day'], version=plan['version'], focus=ids)
    assert web.post('preferences',json=payload).status_code == 422
    payload['focus'] = ids[:3]
    assert web.post('preferences',json=payload).status_code == 200
    assert web.post('preferences',json=payload).status_code == 200
    assert web.post('preferences',json={**payload,'request_id':'stale'}).status_code == 409
    assert web.get('plan').json()['focus'] == ids[:3]
    tomorrow_plan = web.get('plan', params={'day': tomorrow}).json()
    assert tomorrow_plan['carry_focus'] == ids[:3] and not tomorrow_plan['focus']
    assert web.post('preferences', json=dict(request_id='new-order', day=tomorrow,
                    version=tomorrow_plan['version'], focus=[ids[3]])).is_success
    assert web.get('plan', params={'day': tomorrow}).json()['carry_focus'] == ids[:2]
    assert web.post('note',json=dict(request_id='later',note_id=ids[0],version=1,day=tomorrow,waiting='peer')).is_success
    assert ids[0] not in web.get('plan').json()['focus']
    later = web.get('plan',params={'day':tomorrow}).json()
    assert ids[0] in [item['id'] for item in later['waiting']]


def test_atomic_conversion_and_batch(web, mcp_db):
    note = capture(web)
    task = dict(title='Shared', project_id='p1', owner_team_id='team1', type='bug', priority='urgent')
    body = dict(request_id='convert', note_id=note, version=1, tasks=[task])
    assert web.post('drafts',json={**body,'confirmed':False}).status_code == 422
    assert web.post('drafts',json={**body,'confirmed':1}).status_code == 422
    body['confirmed'] = True
    r = web.post('drafts',json=body)
    assert r.is_success, r.text
    assert web.post('drafts',json=body).json() == r.json()
    assert web.post('drafts',json={**body,'request_id':'again'}).status_code == 409
    assert not web.post('drafts',json=dict(request_id='batch',confirmed=True,
        tasks=[task,{**task,'owner_team_id':'team2'}])).is_success
    with mcp_db['factory']() as db:
        rows = TaskService(db,mcp_db['alice']).list_tasks({'q':'Shared'})
        assert len(rows)==1 and rows[0]['status']=='draft' and rows[0]['priority']=='urgent'
        assert 'private-marker' not in str(rows)


def test_scoped_form_and_plan(web,mcp_db):
    task = published_task(mcp_db)
    assert web.get('options/p2').status_code == 403
    assert web.get('options/p1').json()['teams'][0]['id']=='team1'
    assert task['id'] in web.get('plan').text


def test_paused_work_waits_without_a_progress_shortcut(web, mcp_db):
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        TaskService(db, mcp_db['admin']).action(task['id'], 'pause', {
            'expected_version':task['version'], 'reason':'等待反馈',
        })
    plan = web.get('plan').json()
    assert plan['running'] == []
    assert [(row['id'], row['status']) for row in plan['waiting']] == [(task['id'], 'paused')]
    assert not plan['waiting'][0].get('can_progress')


def test_paused_project_waits_without_progress(web, mcp_db):
    from task_center.models import Project

    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        db.get(Project, 'p1').status = 'paused'
        db.commit()
    plan = web.get('plan').json()
    assert plan['running'] == []
    assert [item['id'] for item in plan['waiting']] == [task['id']]
    assert plan['waiting'][0]['project_status'] == 'paused'
    assert not plan['waiting'][0].get('can_progress')


def test_plan_over_one_hundred_tasks_scans_each_view_once(web, mcp_db, monkeypatch):
    import task_center.workbench as wb
    from task_center.models import Task

    with mcp_db['factory']() as db:
        db.add_all([Task(number=f'BATCH-{i}', title='同项目待办', project_id='p1',
                         owner_team_id='team1', assignee_id='alice', acceptor_id='admin',
                         status='todo', created_by='admin') for i in range(105)])
        db.commit()
    scans = []
    original = wb._visible_work

    def count_scan(db, actor, view, args, credential):
        scans.append(view)
        return original(db, actor, view, args, credential)

    monkeypatch.setattr(wb, '_visible_work', count_scan)
    plan = web.get('plan').json()
    assert {item['number'] for item in plan['running']} == {f'BATCH-{i}' for i in range(105)}
    assert sorted(scans) == ['execute', 'review']


def test_workbench_without_projects_keeps_empty_contract(mcp_db, monkeypatch):
    import task_center.workbench as wb

    monkeypatch.setattr(TaskService, 'get_visible_projects', lambda self: [])
    with mcp_db['factory']() as db:
        actor = mcp_db['alice']
        result = wb.workbench(db, actor, {'view':'execute', 'cursor':'old-project'})
        assert result['items'] == [] and result['next_cursor'] is None
        assert result['counts']['all'] == 0 and not any(result['counts'].values())
        assert list(wb.plan_rows(db, actor, 'review')) == []


def test_member_plan_uses_workbench_scope_without_card_details(web, mcp_db, monkeypatch):
    import task_center.workbench as wb
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    task = published_task(mcp_db)
    def unexpected(*args, **kwargs):
        pytest.fail('今日计划无需读取工作台的交付历史、设备选项或接力指令')
    for name in ('_page_deliveries', '_codex_prompt_tasks', '_interactive_page'):
        monkeypatch.setattr(wb, name, unexpected)
    monkeypatch.setattr(wb.devices, 'workbench_dispatch_options', unexpected)
    rows = web.get('plan').json()['running']
    assert [row['id'] for row in rows] == [task['id']]
    assert rows[0]['can_progress']
    assert not {'allowed_actions', 'deliveries', 'lease_id'} & rows[0].keys()
    with mcp_db['factory']() as db:
        key = issue_credential(db, mcp_db['alice'], dict(user_id='alice', project_ids=['p1'],
            name='个人计划', scopes=['workbench:read']))['token']
    shared = dispatch(key, 'get_today_plan', {})['data']['running']
    assert [row['id'] for row in shared] == [task['id']]
    assert 'can_progress' not in shared[0]


def test_self_plugin_capture_replay_and_readonly(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    def token(scopes):
        with mcp_db['factory']() as db:
            return issue_credential(db,mcp_db['alice'],dict(user_id='alice',project_ids=['p1'],
                name='personal',scopes=scopes))['token']
    data = {'request_id':'capture','text':'my note'}
    with pytest.raises(AppError):
        dispatch(token(['workbench:read']),'capture_work',data)
    assert dispatch(token(['workbench:read']),'get_started',{})['data']['state']=='read_only'
    key = token(['workbench:read','tasks:create'])
    first = dispatch(key,'capture_work',data)
    assert first == dispatch(key,'capture_work',data)
    assert dispatch(key,'get_today_plan',{})['data']['notes'][0]['id']==first['data']['note_id']
    assert dispatch(key,'get_started',{})['data']['state']=='empty'


def test_quick_parse_and_duplicate(web, mcp_db):
    from task_center.quick_capture import parse
    members = [{'id':'a','name':'Sam'},{'id':'b','name':'Sam'}]
    candidate = parse('缺陷 导出异常，执行人 Sam，下周一，紧急，验收标准：正确导出',members,date(2026,12,27))
    assert candidate['due_date']=='2026-12-28' and candidate['priority']=='urgent'
    assert candidate['type']=='bug' and not candidate.get('assignee_id')
    assert candidate['acceptance_criteria']=='正确导出'
    row = published_task(mcp_db)
    r = web.post('suggest',json={'text':row['title'],'project_id':'p1'})
    assert r.json()['duplicates'][0]['id']==row['id']
    assert 'acceptance_criteria' in r.json()['missing']
    assert web.post('suggest',json={'text':row['title'],'project_id':'p2'}).status_code==403


def test_mobile_reply_version_and_replay(web,mcp_db):
    task = published_task(mcp_db)
    path = 'reply/'+task['id']
    body = dict(expected_version=task['version'],request_id='reply',text='reply text')
    assert web.post(path,json={**body,'expected_version':999}).status_code==409
    for _ in range(2):
        assert web.post(path,json=body).is_success
    with mcp_db['factory']() as db:
        events = TaskService(db,mcp_db['alice']).list_events(task['id'])
        assert [e['details']['note'] for e in events if e['action']=='reply']==['reply text']


def test_completed_execution_visible_once(web,mcp_db):
    task = published_task(mcp_db,owner_ids=["admin"])
    with mcp_db['factory']() as db:
        for who,action in [('alice','start'),('alice','submit'),('admin','accept')]:
            task = TaskService(db,mcp_db[who]).action(task['id'],action,dict(expected_version=task['version'],summary='done'))
    assert [r['id'] for r in web.get('plan').json()['done']]==[task['id']]


def test_plugin_suggestion_same_as_web_and_confirmed_draft(web,mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    with mcp_db['factory']() as db:
        token = issue_credential(db,mcp_db['alice'],dict(user_id='alice',project_ids=['p1'],
            name='personal',scopes=['workbench:read','tasks:create']))['token']
    args = dict(text='Bug 导出错误，执行人成员甲，验收人管理员，下周一，验收标准：列顺序正确',project_id='p1')
    suggestion = dispatch(token,'suggest_task_draft',args)['data']
    assert web.post('suggest',json=args).json()==suggestion
    assert suggestion['task']['assignee_id']=='alice' and suggestion['task']['acceptor_id']=='admin'
    create = dict(request_id='confirm',task=suggestion['task'])
    result = dispatch(token,'create_task',create)
    assert result['data']['status']=='draft' and result==dispatch(token,'create_task',create)
    started = dispatch(token,'get_started',{})['data']
    assert started['state']=='ready' and started['next_tool']=='get_workbench'
    assert web.post('duplicates',json={'project_id':'p1','titles':[args['text'].upper()]}).json()[0]['id']==result['data']['id']


def test_personal_task_settings_never_change_team_priority(web,mcp_db):
    task = published_task(mcp_db)
    payload = dict(day=web.get('plan').json()['day'],version=0,task_id=task['id'],
                   waiting='private marker',request_id='wait',remind_at='2026-12-20T09:00:00+08:00')
    assert web.post('preferences',json=payload).is_success
    assert web.get('plan').json()['waiting'][0]['waiting']=='private marker'
    with mcp_db['factory']() as db:
        row = TaskService(db,mcp_db['admin']).get_task(task['id'])
        assert 'private marker' not in str(row)
        assert row['version']==task['version'] and row['priority']==task['priority']


def test_plugin_pages_and_revocation(mcp_db):
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.entrypoints.mcp.service import dispatch,issue_credential
    with mcp_db['factory']() as db:
        key = issue_credential(db,mcp_db['alice'],dict(user_id='alice',project_ids=['p1'],
            name='personal',scopes=['workbench:read','tasks:create']))
    for i in range(2):
        data = dict(request_id=str(i),text='note'+str(i))
        dispatch(key['token'],'capture_work',data)
    page = dispatch(key['token'],'get_today_plan',dict(limit=1))['data']
    assert len(page['notes'])==1 and page['next_offset']==1
    second = dispatch(key['token'],'get_today_plan',dict(limit=1,offset=1))['data']
    assert page['notes']!=second['notes'] and second['next_offset'] is None
    with mcp_db['factory']() as db:
        db.get(AgentCredential,key['id']).active=False
        db.commit()
    with pytest.raises(AppError):
        dispatch(key['token'],'capture_work',data)


def test_new_user_first_draft_and_template_version(web,mcp_db):
    from sqlalchemy import select
    from task_center.models import AuditEvent,FieldTemplate
    with mcp_db['factory']() as db:
        db.add(FieldTemplate(id='tpl',type='bug',name='Export',fields={'actual':'wrong order'},version=2))
        db.commit()
    page = web.get('plan').json()
    assert not page['purpose'] and not page['running']
    assert web.post('preferences',json=dict(day=page['day'],version=0,purpose='development',request_id='start')).is_success
    assert web.get('plan').json()['purpose']=='development'
    note = capture(web)
    body = dict(request_id='draft',confirmed=True,note_id=note,version=1,tasks=[dict(
        title='Export',type='bug',project_id='p1',owner_team_id='team1',template_id='tpl',template_version=1,
        fields={'actual':'wrong order'},assignee_id='alice',acceptor_id='admin',due_date='2026-12-31',
        acceptance_criteria='correct order')])
    assert web.post('drafts',json=body).status_code==409
    body['tasks'][0]['template_version']=2
    task = web.post('drafts',json=body).json()['items'][0]
    with mcp_db['factory']() as db:
        audit = db.scalar(select(AuditEvent).where(AuditEvent.action=='task.apply_template'))
        assert audit.details==dict(task_id=task['id'],template_id='tpl',version=2)
        admin = TaskService(db,mcp_db['admin'])
        task = admin.get_task(task['id'])
        assert task['status']=='draft' and 'private-marker' not in str(task)
        for who,action in [('admin','publish'),('alice','start'),('alice','submit'),('admin','accept')]:
            task = TaskService(db,mcp_db[who]).action(task['id'],action,dict(expected_version=task['version'],summary='done'))
    assert web.get('plan').json()['done'][0]['id']==task['id']


def test_quick_parse_word_boundaries():
    from task_center.quick_capture import parse
    row = parse('\n Debug workflow highlights', [], date(2026, 12, 1))
    assert row['title'] == 'Debug workflow highlights'
    assert 'type' not in row and row['priority'] == 'normal'
    bug = parse('Bug: workflow HIGH', [], date(2026, 12, 1))
    assert bug['type'] == 'bug' and bug['priority'] == 'high'


def test_quick_capture_english_name_boundaries():
    from task_center.quick_capture import parse
    members = [dict(name="Ann",id="a"),dict(name="Bob",id="b")]
    row = parse("assignee: Anna, reviewer: bOB",members,date(2026,12,1))
    assert "assignee_id" not in row
    assert row["acceptor_id"] == "b"
