from concurrent.futures import ThreadPoolExecutor
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from task_center.api import router as api
from task_center.automation import router as automation
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import Task, Delivery, ProjectMember
from task_center.services import TaskService
from task_center.workbench import router
from task_center.workbench_models import TaskIntent
from test_mcp import mcp_db, published_task, new_draft
from test_plugin_pairing import login

BASE = '/api/v1/workbench'


@pytest.fixture
def web(mcp_db,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://app.test')
    app = FastAPI()
    app.include_router(api)
    app.include_router(automation)
    app.include_router(router)

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        return JSONResponse({'code':exc.code},status_code=exc.status)

    with TestClient(app) as client:
        yield client


def key(ctx, scopes=('workbench:read',), types=()):
    with ctx['factory']() as db:
        return issue_credential(db,ctx['alice'],dict(name='插件', user_id='alice', project_ids=['p1'],
                                task_types=list(types), scopes=list(scopes)))['token']


def board(token,**kwargs):
    return dispatch(token,'get_workbench',kwargs)['data']


def test_card_defaults_to_five_but_keeps_full_counts_and_explicit_limit(mcp_db):
    for n in range(7):
        published_task(mcp_db,title=f'分页用例 {n}')
    token = key(mcp_db)
    first = board(token)
    assert len(first['items']) == 5
    assert first['counts']['all'] == 7
    second = board(token,cursor=first['next_cursor'])
    assert second['counts'] == first['counts']
    assert len(second['items']) == 2 and second['next_cursor'] is None
    assert [t['id'] for t in first['items']+second['items']] == [t['id'] for t in board(token,limit=100)['items']]


def intent(token,row,action,request_id='once',**kwargs):
    args = dict(task_id=row['id'],expected_version=row['version'],request_id=request_id,action=action,**kwargs)
    return dispatch(token,'create_task_intent',args)['data']


def test_dashboard_does_not_expand_execution_rights(mcp_db,web):
    task = published_task(mcp_db,human_confirm=False,description='保密内容')
    published_task(mcp_db,title='其他执行任务',type='bug')
    token = key(mcp_db)
    with pytest.raises(AppError):
        board(mcp_db['token'])
    with pytest.raises(AppError):
        board(token,project_id='p2')
    login(web)
    items = web.get('/api/v1/automation').json()['tasks']
    first = board(token,limit=1)
    assert first['counts']['all']==len(items)==2
    second = board(token,limit=1,cursor=first['next_cursor'])
    assert first['items'][0]['id'] != second['items'][0]['id']
    assert second['next_cursor'] is None
    assert {r['id']:r['phase'] for r in items} == {r['id']:r['phase'] for r in board(token)['items']}
    restricted = key(mcp_db, ('workbench:read','tasks:read'), ['development'])
    result = board(restricted)
    assert result['counts']['all'] == 1
    assert '保密内容' not in str(result)
    row, = result['items']
    assert row['allowed_actions'] == ['authorize']
    assert 'ai_instructions' not in row and 'source_file_ids' not in row
    assert not row['delivery']
    with pytest.raises(AppError):
        dispatch(restricted,'get_task',dict(task_id=task['id']))
    assert board(token,phase='running')['items']==[]
    assert board(token,phase='running')['counts']==first['counts']
    assert web.get(BASE,params={'q':task['number']}).json()['items'][0]['id']==task['id']
    opts = dispatch(restricted,'get_task_form_options',{'project_id':'p1'})['data']
    assert opts['types']==[dict(id='development',name='开发任务')]
    assert {m['id'] for m in opts['members']}=={'admin','alice'}
    with pytest.raises(AppError):
        dispatch(restricted,'get_task_form_options',{'project_id':'p2'})


def test_confirm_only_by_browser_owner_and_once(web,mcp_db):
    task = published_task(mcp_db,human_confirm=False)
    token = key(mcp_db)
    link = intent(token,task,'authorize')
    assert link == intent(token,task,'authorize')
    assert link['url']=='https://app.test/automation?intent='+link['id']
    path = BASE+'/intents/'+link['id']
    assert web.get(path).status_code == 401
    login(web,'bob')
    assert web.get(path).status_code == 404
    headers = login(web)
    assert web.get(path).json()['task']['version']==task['version']
    assert web.post(path+'/confirm',json={}).status_code == 403
    assert web.post(path+'/confirm',headers=headers,json={}).status_code == 400
    assert web.post(path+'/confirm',headers=headers,json={'expected_version':99}).status_code == 422
    with mcp_db['factory']() as db:
        assert db.scalar(select(TaskIntent.digest)) != link['id']
        assert not db.get(Task,task['id']).ai_execution_confirmed
    def consume(_):
        return web.post(path+'/confirm',headers=headers,json={'ai_instructions':'修复导出并回归'}).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(consume,[1,2]))==[200,410]
    assert web.get(path).status_code==410
    updated = board(token)['items'][0]
    assert 'revoke' in updated['allowed_actions']
    revoke = intent(token,updated,'revoke','revoke')
    assert web.post(BASE+'/intents/'+revoke['id']+'/confirm',headers=headers,json={}).status_code==200
    assert not board(token)['items'][0]['confirmed']


@pytest.mark.parametrize('change,expected',[('version',409),('revoked',403),('project',403),('expired',410)])
def test_recheck_at_confirmation(web,mcp_db,change,expected):
    row = published_task(mcp_db,human_confirm=False)
    token = key(mcp_db)
    link = intent(token,row,'authorize')
    with mcp_db['factory']() as db:
        item = db.scalar(select(TaskIntent))
        if change=='version':
            db.get(Task,row['id']).version += 1
        if change=='revoked':
            db.get(AgentCredential,item.credential_id).active=False
        if change=='project':
            db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')))
        if change=='expired':
            item.expires_at='2000-01-01'
        db.commit()
    response = web.post(BASE+'/intents/'+link['id']+'/confirm',headers=login(web),json={'ai_instructions':'重新执行'})
    assert response.status_code==expected
    with mcp_db['factory']() as db:
        assert not db.get(Task,row['id']).ai_execution_confirmed


def test_created_and_publish(web,mcp_db):
    task = new_draft(mcp_db,human_confirm=False,assignee_id='alice',due_date='2026-12-31')
    token = key(mcp_db)
    row, = board(token,view='created')['items']
    assert row['id']==task['id'] and row['allowed_actions']==['publish']
    link = intent(token,row,'publish')
    response = web.post(BASE+'/intents/'+link['id']+'/confirm',headers=login(web),json={})
    assert response.status_code==200
    assert board(token)['items'][0]['phase']=='missing'


@pytest.mark.parametrize('action',['accept','reject'])
def test_human_review_on_current_delivery_only(web,mcp_db,action):
    task = published_task(mcp_db,acceptor_id='alice')
    token = key(mcp_db)
    with mcp_db['factory']() as db:
        service=TaskService(db,mcp_db['alice'])
        started = service.action(task['id'],'start',{'expected_version':task['version']})
        service.action(task['id'],'submit',{'expected_version':started['version'],'summary':'交付内容','test_evidence':'验收证据'})
    row, = board(token,view='review')['items']
    assert not row['delivery'] and row['delivery_id']
    assert row['allowed_actions']==['accept','reject']
    headers=login(web)
    assert web.get(BASE,params={'view':'review'}).json()['items'][0]['delivery']['summary']=='交付内容'
    with pytest.raises(AppError):
        intent(token,row,action,delivery_id='stale')
    link = intent(token,row,action,delivery_id=row['delivery_id'])
    path = BASE+'/intents/'+link['id']
    assert web.get(path).json()['delivery']['test_evidence']=='验收证据'
    if action=='reject':
        assert web.post(path+'/confirm',headers=headers,json={}).status_code==400
    response = web.post(path+'/confirm',headers=headers,json={'reason':'操作结果'})
    assert response.status_code==200
    assert not board(token,view='review')['items']


@pytest.mark.parametrize('historical',[True,False])
def test_review_completed_and_return_by_browser_only(web,mcp_db,historical):
    task = published_task(mcp_db,acceptor_id='alice')
    token = key(mcp_db)
    with mcp_db['factory']() as db:
        if historical:
            db.get(Task,task['id']).status='accepted'
            db.commit()
        else:
            service=TaskService(db,mcp_db['alice'])
            started = service.action(task['id'],'start',{'expected_version':task['version']})
            pending = service.action(task['id'],'submit',{'expected_version':started['version'],'summary':'发布版本'})
            service.action(task['id'],'accept',{'expected_version':pending['version']})
    assert board(token,view='review')['items']==[]
    page=board(token,view='review',phase='completed')
    row,=page['items']
    assert page['counts']=={'all':1,'review':0,'completed':1}
    assert row['allowed_actions']==['return_accepted']
    assert bool(row['delivery_id']) != historical
    if not historical:
        with pytest.raises(AppError):
            intent(token,row,'return_accepted',delivery_id=None)
    link = intent(token,row,'return_accepted',delivery_id=row['delivery_id'])
    path = BASE+'/intents/'+link['id']
    headers=login(web)
    assert bool(web.get(path).json()['delivery']) != historical
    assert web.post(path+'/confirm',headers=headers,json={}).status_code==400
    assert web.post(path+'/confirm',headers=headers,json={'reason':'补充材料'}).json()['status']=='in_progress'
    assert web.post(path+'/confirm',headers=headers,json={'reason':'再次确认'}).status_code==410
    assert 'return_reason' not in board(token,view='execute')['items'][0]
    detail_token = key(mcp_db, ('tasks:read','workbench:read'))
    assert board(detail_token,view='execute')['items'][0]['return_reason']=='补充材料'
    assert web.get('/api/v1/automation').json()['tasks'][0]['return_reason']=='补充材料'
    if not historical:
        args={'task_id':task['id']}
        modern=dispatch(detail_token,'get_task',args)['data']['latest_delivery']['reviews']
        legacy=dispatch(mcp_db['token'],'get_task',args)['data']['latest_delivery']['reviews']
        assert [r['result'] for r in modern]==['accept','return_accepted']
        assert legacy[-1]['result']=='reject' and legacy[-1]['after_acceptance']
    with mcp_db['factory']() as db:
        assert db.query(Delivery).count()==int(not historical)


def test_personal_panel_matches_actions_and_pause_reason(web,mcp_db):
    row=published_task(mcp_db)
    login(web)
    with mcp_db['factory']() as db:
        service=TaskService(db,mcp_db['alice'])
        panel=web.get('/api/v1/automation').json()
        assert panel['as_of'] and panel['tasks'][0]['allowed_actions']==service.get_task(row['id'])['allowed_actions']
        paused=TaskService(db,mcp_db['admin']).action(row['id'],'pause',{'expected_version':row['version'],'reason':'需要新样例'})
    task=web.get('/api/v1/automation').json()['tasks'][0]
    assert task['pause_reason']=='需要新样例'
    assert task['version']==paused['version'] and 'submit' not in task['allowed_actions']


@pytest.mark.parametrize('action,status',[('accept','accepted'),('reject','in_progress')])
def test_browser_can_review_import_without_inventing_a_delivery(web,mcp_db,action,status):
    from task_center.models import ImportBatch
    row=published_task(mcp_db,acceptor_id='alice',human_confirm=False)
    with mcp_db['factory']() as db:
        db.add(ImportBatch(id='batch',source_name='示例',source_sha256='sample',source_storage_key='synthetic',created_by='admin'))
        db.flush()
        task=db.get(Task,row['id'])
        task.status='pending_review'
        task.source_batch_id='batch'
        task.source_status='开发完成，待验收'
        db.commit()
    token=key(mcp_db)
    item,=board(token,view='review')['items']
    assert item['allowed_actions']==['accept','reject']
    assert item['delivery_id'] is None and item['delivery'] is None
    link=intent(token,item,action,delivery_id=None)
    path=BASE+'/intents/'+link['id']
    headers=login(web)
    assert web.get(path).json()['delivery'] is None
    assert web.post(path+'/confirm',headers=headers,json={'reason':'核对导入记录'}).json()['status']==status
    with mcp_db['factory']() as db:
        assert db.query(Delivery).count()==0


def test_role_change_between_link_and_confirmation_invalidates_intent(web,mcp_db):
    from task_center.models import TaskOwner
    row=published_task(mcp_db,acceptor_id='alice',assignee_id='admin',human_confirm=False)
    with mcp_db['factory']() as db:
        task=db.get(Task,row['id'])
        task.status='pending_review'
        db.add(Delivery(id='version-a',task_id=task.id,created_by='admin',version=1,summary='仅限验收人'))
        db.commit()
    token=key(mcp_db)
    item,=board(token,view='review')['items']
    assert item['delivery_id']=='version-a' and item['delivery'] is None
    assert not board(token,view='execute')['items']
    link=intent(token,item,'accept',delivery_id='version-a')
    headers=login(web)
    path=BASE+'/intents/'+link['id']
    assert web.get(path).json()['delivery']['summary']=='仅限验收人'
    with mcp_db['factory']() as db:
        db.get(Task,row['id']).acceptor_id='admin'
        db.query(TaskOwner).filter_by(user_id='alice',task_id=row['id']).delete()
        db.commit()
    assert board(token,view='review')['counts']['all']==0
    assert web.post(path+'/confirm',headers=headers,json={}).status_code==403
    with mcp_db['factory']() as db:
        assert db.get(Task,row['id']).status=='pending_review'


def test_delivery_history_queries_are_batched_and_roles_match(mcp_db):
    from sqlalchemy import insert,event
    from task_center.models import TaskOwner,TaskReview
    from task_center.workbench import workbench
    with mcp_db['factory']() as db:
        db.execute(insert(Task),[dict(id=f't{i}',number=f'R{i}',title='业务回归',
                project_id='p1',owner_team_id='team1',status='pending_review',created_by='admin',
                assignee_id='admin',acceptor_id='alice' if i%2==0 else 'admin') for i in range(200)])
        db.add(TaskOwner(task_id='t1',user_id='alice'))
        db.execute(insert(Delivery),[dict(id=f'd{i}-{v}',task_id=f't{i}',created_by='admin',version=v,
                summary=f'版本 {v}，任务 {i}') for i in range(200) for v in (1,2)])
        db.add(TaskReview(task_id='t1',delivery_id='d1-1',reviewer_id='alice',result='reject',reason='需修订'))
        db.commit()

    def current(limit):
        with mcp_db['factory']() as db:
            queries=[]
            def count(*args):
                queries.append(1)
            event.listen(db.bind,'before_cursor_execute',count)
            try:
                page=workbench(db,mcp_db['alice'],dict(view='review',limit=limit))
            finally:
                event.remove(db.bind,'before_cursor_execute',count)
            return page,len(queries)

    small,small_queries=current(1)
    large,large_queries=current(100)
    assert small['counts']==large['counts'] and small['counts']['review']==101
    assert large_queries <= small_queries+2
    with mcp_db['factory']() as db:
        svc=TaskService(db,mcp_db['alice'])
        remaining=workbench(db,mcp_db['alice'],dict(view='review',cursor=large['next_cursor']))
        rows=large['items']+remaining['items']
        assert {r['id'] for r in rows}=={t['id'] for t in svc.list_tasks({'mine':True})}
        owner=next(r for r in rows if r['id']=='t1')
        assert owner['deliveries']==svc.list_deliveries('t1')
        assert owner['delivery_id']=='d1-2' and owner['delivery_version']==2
        assert owner['last_report_at'] is None
    masked=board(key(mcp_db),view='review',limit=100)
    assert masked['counts']==large['counts']
    assert all(not r['deliveries'] and r['delivery_id'] for r in masked['items'])

def test_form_options_include_dates_only_for_members_of_the_selected_project(mcp_db):
    from task_center.models import Availability
    with mcp_db['factory']() as db:
        for member in ('alice','bob'):
            db.add(Availability(user_id=member,kind='vacation',start_date='2099-01-01',end_date='2099-01-07',reason='不公开'))
        db.commit()
    token = key(mcp_db, ('workbench:read','tasks:create'))
    opts = dispatch(token,'get_task_form_options',{'project_id':'p1'})['data']
    assert opts['leave_periods']==[dict(user_id='alice',kind='vacation',start_date='2099-01-01',end_date='2099-01-07')]
    assert 'alice' in {m['id'] for m in opts['members']}
