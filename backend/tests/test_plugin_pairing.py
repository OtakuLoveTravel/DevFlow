"""Device grants tested with real cookies, CSRF, SQLite and credential issuance."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import re

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse
import pytest
from sqlalchemy import delete, select

from task_center import plugin_pairing as pairing
from task_center.api import router as api
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import authenticate, dispatch, load_extensions, tool_visible
from task_center.models import AuditEvent, ProjectMember, User
from test_mcp import mcp_db

URL = '/api/v1/plugin-pairing'
APPROVAL = dict(project_ids=['p1'], can_create=False, trust_http=False)


@pytest.fixture
def client(mcp_db, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://tasks.example.test')
    pairing._grants.clear()
    pairing._starts.clear()
    pairing._polls.clear()
    app = FastAPI()
    app.include_router(api)
    app.include_router(pairing.router)

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        return JSONResponse({'code':exc.code}, status_code=exc.status)

    with TestClient(app) as c:
        yield c
    pairing._grants.clear()
    pairing._starts.clear()
    pairing._polls.clear()


def login(c, username='alice'):
    response = c.post('/api/v1/auth/login',json={'email':username+'@test.local','password':'Member123!'})
    return {'x-csrf-token':response.json()['csrf_token']}


def start(c, client='codex'):
    item = c.post(URL+'/start',json={'client':client}).json()
    assert re.fullmatch('[A-Z2-9]{4}-[A-Z2-9]{4}', item['user_code'])
    assert item['interval'] == 3 and item['expires_in'] == 600
    return URL+'/'+item['id'], {k:item[k] for k in ('id','device_code')}, item['user_code']


def poll(c, payload):
    return c.post(URL+'/poll',json=payload).json()


@pytest.mark.parametrize('client_name,create', [('codex',False),('claude',True),('codebuddy',False),('codebuddy-ide',True),('cursor',False)])
def test_device_single_use_and_scopes(client, client_name, create, mcp_db, caplog):
    path, data, code = start(client, client_name)
    assert client.get(path).status_code == 401
    assert poll(client, data) == {'status':'pending'}
    assert client.post(URL+'/poll', json=data).status_code == 429
    headers = login(client)
    info = client.get(path).json()
    assert info['client'] == client_name and info['user_code'] == code and info['status'] == 'pending'
    assert 'device_code' not in info
    assert client.post(path+'/approve',json=APPROVAL).status_code == 403
    for extra in [{'project_ids':[]},{'can_create':'false'},{'scopes':['tasks:manage']},{'user_id':'bob'}]:
        assert client.post(path+'/approve',headers=headers,json={**APPROVAL, **extra}).status_code == 422
    assert client.post(path+'/approve',headers=headers,json=dict(APPROVAL,project_ids=['p2'])).status_code == 403
    if client_name == 'cursor':
        for option in ('can_dispatch', 'can_work'):
            assert client.post(path+'/approve',headers=headers,json={**APPROVAL,option:True}).status_code == 403
    assert client.post(path+'/approve',headers=headers,json=dict(APPROVAL,can_create=create,can_dispatch=client_name=='claude')).json() == {'status':'approved'}
    assert client.post(path+'/approve',headers=headers,json=APPROVAL).status_code == 409
    assert poll(client,dict(data,device_code='incorrect')) == {'status':'expired'}
    with mcp_db['factory']() as db:
        assert db.query(AgentCredential).count() == 1  # fixture key only
    with ThreadPoolExecutor(5) as executor:
        replies = list(executor.map(lambda _:poll(client,data),range(5)))
    success, = [r for r in replies if 'token' in r]
    assert success['status'] == 'connected'
    assert poll(client,data) == {'status':'connected'}
    assert client.get(path).json()['status'] == 'connected'
    assert client.post(path+'/deny',headers=headers,json={}).status_code == 409
    with mcp_db['factory']() as db:
        assert db.query(AgentCredential).count() == 2
        key, user = authenticate(db,success['token'])
        assert key.id == success['credential_id'] and key.project_ids == ['p1'] and user.id == 'alice'
        assert key.scopes == ['tasks:read', 'workbench:read'] + (['tasks:create'] if create else []) + (['tasks:dispatch'] if client_name=='claude' else [])
        remaining = datetime.fromisoformat(success['expires_at']) - datetime.now(timezone.utc)
        assert timedelta(days=89) < remaining <= timedelta(days=90)
        public = repr(list(db.scalars(select(AuditEvent.details)))) + repr(pairing._grants) + caplog.text + client.get(path).text
        assert success['token'] not in public and data['device_code'] not in public
    login(client,'bob')
    assert client.get(path).json()['status'] == 'expired'


@pytest.mark.parametrize('change',['logout','disable','membership','password','viewer'])
def test_credential_never_minted_after_access_loss(client, mcp_db, change):
    path, data, _ = start(client)
    headers = login(client)
    assert client.post(path+'/approve',headers=headers,json=APPROVAL).status_code == 200
    if change == 'logout':
        assert client.post('/api/v1/auth/logout',headers=headers).status_code == 200
    else:
        with mcp_db['factory']() as db:
            user = db.get(User,'alice')
            if change == 'disable':
                user.active = False
            if change == 'membership':
                db.execute(delete(ProjectMember).where(ProjectMember.user_id=='alice'))
            if change == 'password':
                user.must_change_password = True
            if change == 'viewer':
                user.role = 'viewer'
            db.commit()
    assert poll(client,data) == {'status':'denied'}
    with mcp_db['factory']() as db:
        assert db.query(AgentCredential).count() == 1


def test_private_http_and_expiry(client,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://192.168.1.105:18016')
    headers = login(client)
    path, data, _ = start(client)
    assert client.post(path+'/approve',headers=headers,json=APPROVAL).status_code == 403
    assert client.post(path+'/approve',headers=headers,json=dict(APPROVAL,trust_http=True)).status_code == 200
    assert poll(client,data)['status'] == 'connected'
    path, data, _ = start(client)
    assert client.post(path+'/deny',json={}).status_code == 403
    assert client.post(path+'/deny',headers=headers,json={}).json() == {'status':'denied'}
    assert poll(client,data) == {'status':'denied'}
    assert client.post(path+'/approve',headers=headers,json=dict(APPROVAL,trust_http=True)).status_code == 409
    path, data, _ = start(client)
    monkeypatch.setattr(pairing,'monotonic',lambda:pairing._grants[data['id']].deadline)
    assert poll(client,data) == {'status':'expired'}
    assert client.get(path).json()['status'] == 'expired'
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://public.example.test')
    assert client.post(URL+'/start',json={'client':'claude'}).status_code == 403


def test_rate_and_capacity_limits(client,monkeypatch):
    assert client.post(URL+'/start',json={'client':'random'}).status_code == 422
    for _ in range(12):
        start(client)
    assert client.post(URL+'/start',json={'client':'codex'}).status_code == 429
    monkeypatch.setattr(pairing,'MAX_GRANTS',12)
    t = pairing.monotonic()
    monkeypatch.setattr(pairing,'monotonic',lambda:t+61)
    assert client.post(URL+'/start',json={'client':'codex'}).status_code == 429
    monkeypatch.setattr(pairing,'monotonic',lambda:t+601)
    start(client)
    assert len(pairing._grants) == 1


@pytest.mark.parametrize('change',['revoke','expire','remove_project'])
def test_connected_is_a_receipt_not_a_live_grant(client,mcp_db,change):
    from task_center.entrypoints.mcp.service import dispatch
    from test_mcp import published_task
    published_task(mcp_db,human_confirm=False)
    path,data,_=start(client)
    assert client.post(path+'/approve',headers=login(client),json=APPROVAL).status_code==200
    receipt=poll(client,data)
    assert dispatch(receipt['token'],'get_workbench',{})['data']['counts']['all']==1
    with mcp_db['factory']() as db:
        key=db.get(AgentCredential,receipt['credential_id'])
        if change=='expire':
            key.expires_at='2000-01-01T00:00:00+00:00'
        elif change=='revoke':
            key.active=False
        else:
            db.execute(delete(ProjectMember).where(ProjectMember.user_id=='alice'))
        db.commit()
    if change=='remove_project':
        assert dispatch(receipt['token'],'get_workbench',{})['data']['items']==[]
    else:
        with pytest.raises(AppError) as error:
            dispatch(receipt['token'],'get_workbench',{})
        assert error.value.status==401
    assert poll(client,data)=={'status':'connected'}
    assert dispatch(mcp_db['token'],'list_my_tasks',{})['ok']


def test_codex_all_projects_tracks_membership(client, mcp_db):
    headers = login(client)
    path, data, _ = start(client)
    full = dict(APPROVAL, project_ids=[], all_projects=True, can_create=True, can_dispatch=True, can_work=True)
    for invalid in [dict(full, project_ids=['p1']), dict(full, can_work=False)]:
        assert client.post(path+'/approve', headers=headers, json=invalid).status_code == 422
    other, _, _ = start(client, 'claude')
    assert client.post(other+'/approve', headers=headers, json=full).status_code == 403
    assert client.post(path+'/approve', headers=headers, json=full).status_code == 200
    reply = poll(client, data)
    with mcp_db['factory']() as db:
        key, actor = authenticate(db, reply['token'])
        assert key.all_projects and actor.project_ids == ['p1']
        assert {'tasks:create', 'tasks:dispatch', 'workbench:execute'} <= set(key.scopes)
        db.add(ProjectMember(project_id='p2', user_id='alice', role='member'))
        db.commit()
        key, actor = authenticate(db, reply['token'])
        assert set(key.project_ids) == set(actor.project_ids) == {'p1', 'p2'}
        db.execute(delete(ProjectMember).where(ProjectMember.user_id=='alice', ProjectMember.project_id=='p1'))
        db.commit()
        key, actor = authenticate(db, reply['token'])
        assert key.project_ids == actor.project_ids == ['p2']


@pytest.mark.parametrize('opt_in', [False, True])
def test_workspace_insights_opt_in_stays_read_only_and_live(client, mcp_db, opt_in):
    path, data, _ = start(client)
    headers = login(client)
    approval = {**APPROVAL, 'can_read_workspace': True} if opt_in else APPROVAL
    assert client.post(path+'/approve',headers=headers,json=approval).json() == {'status':'approved'}
    token = poll(client, data)['token']
    load_extensions()
    read_tools = ('get_team_flow', 'get_node_activity', 'list_flow_events')
    with mcp_db['factory']() as db:
        key, _ = authenticate(db,token)
        assert ('workspace:read' in key.scopes) is opt_in
        assert 'tasks:manage' not in key.scopes
        assert all(tool_visible(tool,key) is opt_in for tool in read_tools)
        assert not tool_visible('edit_task', key)
    if not opt_in:
        with pytest.raises(AppError, match='workspace:read|tasks:manage'):
            dispatch(token, 'get_team_flow', {'project_id':'p1'})
        return
    flow = dispatch(token, 'get_team_flow', {'project_id':'p1'})
    assert flow['ok'] and 'nodes' in flow['data']
    assert dispatch(token, 'list_flow_events', {'run_id':'p1'})['ok']
    for tool, args in [('get_team_flow', {'project_id':'p2'}), ('list_flow_events', {'run_id':'p2'})]:
        with pytest.raises(AppError) as e:
            dispatch(token, tool, args)
        assert e.value.code == 'FORBIDDEN'
    with mcp_db['factory']() as db:
        db.execute(delete(ProjectMember).where(ProjectMember.project_id=='p1', ProjectMember.user_id=='alice'))
        db.commit()
    with pytest.raises(AppError) as e:
        dispatch(token, 'get_team_flow', {'project_id':'p1'})
    assert e.value.code == 'FORBIDDEN'
