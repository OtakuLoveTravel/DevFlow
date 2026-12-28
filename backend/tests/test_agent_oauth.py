import base64
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import select

from task_center import agent_oauth as oauth
from task_center.api import router as api
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.api import router as agent_api
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import authenticate, dispatch
from task_center.models import ProjectMember
from task_center.oauth_models import OAuthGrant
from test_mcp import mcp_db
from test_plugin_pairing import login

ISSUER='https://devflow.test'
RESOURCE=ISSUER+'/mcp'
CALLBACK='https://client.test/callback'
VERIFIER='a'*50
CLIENTS='TASK_CENTER_MCP_OAUTH_CLIENTS'
PARAMS=dict(client_id='demo',redirect_uri=CALLBACK,state='state_value',response_type='code',
            code_challenge_method='S256',resource=RESOURCE,
            code_challenge=base64.urlsafe_b64encode(sha256(VERIFIER.encode()).digest()).decode().rstrip('='))
APPROVAL=dict(approve=True,project_ids=['p1'])


@pytest.fixture
def client(mcp_db,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL',ISSUER)
    monkeypatch.setenv(CLIENTS,json.dumps({'demo':[CALLBACK],'another':[CALLBACK]}))
    app=FastAPI()
    app.include_router(oauth.router)
    app.include_router(api)
    app.include_router(agent_api)

    @app.exception_handler(AppError)
    async def error(request,exc):
        return JSONResponse({'code':exc.code},status_code=exc.status)

    with TestClient(app,base_url=ISSUER) as c:
        yield c


def grant(c,**changes):
    params=dict(PARAMS,**changes)
    headers=login(c)
    res=c.post('/oauth/authorize',params=params,headers=headers,json=APPROVAL)
    target=res.json()['redirect_to']
    assert target.startswith(CALLBACK+'?')
    query=parse_qs(urlsplit(target).query)
    assert query['state']==[PARAMS['state']]
    return dict(client_id='demo',redirect_uri=CALLBACK,resource=RESOURCE,grant_type='authorization_code',
                code_verifier=VERIFIER,code=query['code'][0])


def issue(c,data):
    res=c.post('/oauth/token',data=data)
    assert res.status_code==200 and res.headers['cache-control']=='no-store'
    assert res.json()['expires_in']==900
    return res.json()['access_token']


def test_explicit_https_discovery(client,monkeypatch):
    meta='/.well-known/oauth-protected-resource/mcp'
    assert client.get(meta).json()['resource']==RESOURCE
    assert client.get('/.well-known/oauth-authorization-server').json()['code_challenge_methods_supported']==['S256']
    assert ISSUER+meta in oauth.challenge()
    assert client.get(meta,headers={'host':'wrong.test'}).status_code==404
    for config in ['{}','invalid','{"demo":["https://*.example.test"]}','{"demo":["http://client.test"]}']:
        monkeypatch.setenv(CLIENTS,config)
        assert client.get(meta).status_code==404 and oauth.challenge()=='Bearer'
    monkeypatch.setenv(CLIENTS,json.dumps({'demo':[CALLBACK]}))
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://192.168.1.105:18016')
    assert client.get(meta).status_code==404 and oauth.challenge()=='Bearer'


def test_authorization_requires_explicit_human_consent(client,mcp_db):
    path='/oauth/authorize'
    assert '打开登录页' in client.get(path,params=PARAMS).text
    assert client.post(path,params=PARAMS,json=APPROVAL).status_code==401
    headers=login(client)
    page=client.get(path,params=PARAMS)
    assert '项目一' in page.text and '项目二' not in page.text
    assert 'no-store' in page.headers['cache-control'] and "frame-ancestors 'none'" in page.headers['content-security-policy']
    assert client.post(path,params=PARAMS,json=APPROVAL).status_code==403
    for invalid in [dict(redirect_uri=CALLBACK+'?next=foo'),dict(client_id='unknown'),dict(state=''),
                    dict(scope='tasks:manage'),dict(code_challenge_method='plain'),dict(resource=ISSUER)]:
        assert client.post(path,params={**PARAMS,**invalid},headers=headers,json=APPROVAL).status_code==400
    for projects in [[],['p2']]:
        assert client.post(path,params=PARAMS,headers=headers,json=dict(approve=True,project_ids=projects)).status_code==400
    res=client.post(path,params=PARAMS,headers=headers,json=dict(approve=False,project_ids=[]))
    assert 'error=access_denied' in res.json()['redirect_to']
    with mcp_db['factory']() as db:
        assert db.query(OAuthGrant).count()==0


def test_pkce_audience_scope_revocation_and_rotation(client,mcp_db,monkeypatch):
    form=grant(client)
    for change in [dict(code_verifier='z'*50),dict(client_id='another'),dict(redirect_uri=ISSUER),
                   dict(resource=ISSUER+'/api'),dict(grant_type='password'),dict(scope='tasks:manage')]:
        assert client.post('/oauth/token',data={**form,**change}).status_code==400
    token=issue(client,form)
    assert dispatch(token,'get_workbench',{})['ok']
    with pytest.raises(AppError):
        dispatch(token,'list_my_tasks',{})
    with mcp_db['factory']() as db:
        with pytest.raises(AppError):
            authenticate(db,token)
        key,_=authenticate(db,token,mcp=True)
        assert key.project_ids==['p1'] and key.scopes==['workbench:read']
        assert form['code'] != db.scalar(select(OAuthGrant)).code_hash and token != key.token_hash
        kid=key.id
    headers={'x-csrf-token':client.get('/api/v1/auth/me').json()['csrf_token']}
    root='/api/v1/agent-credentials/'+kid
    assert client.post(root+'/rotate',headers=headers,json={'permanent':True}).status_code==403
    assert client.patch(root+'/scopes',headers=headers,json={'scopes':['tasks:manage'],'expected_scopes':['workbench:read']}).status_code==403
    assert client.post('/oauth/revoke',data=dict(client_id='another',token=token)).status_code==200
    assert dispatch(token,'get_workbench',{})['ok']
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://other.test')
    with pytest.raises(AppError):
        dispatch(token,'get_workbench',{})
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL',ISSUER)
    for _ in range(2):
        assert client.post('/oauth/revoke',data=dict(client_id='demo',token=token)).status_code==200
    with pytest.raises(AppError):
        dispatch(token,'get_workbench',{})
    assert dispatch(mcp_db['token'],'list_my_tasks',{})['ok']


def test_code_replay_revokes_first_token(client,mcp_db):
    form=grant(client)
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda _:client.post('/oauth/token',data=form),range(2)))
    assert sorted(r.status_code for r in results)==[200,400]
    token=next(r for r in results if r.status_code==200).json()['access_token']
    with pytest.raises(AppError):
        dispatch(token,'get_workbench',{})
    with mcp_db['factory']() as db:
        assert db.query(AgentCredential).count()==2


@pytest.mark.parametrize('change',['expired','logout','lost_project'])
def test_recheck_before_token(client,mcp_db,change):
    form=grant(client)
    with mcp_db['factory']() as db:
        if change=='expired':
            db.scalar(select(OAuthGrant)).expires_at='2000-01-01'
        if change=='lost_project':
            db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')))
        if change=='logout':
            headers={'x-csrf-token':client.get('/api/v1/auth/me').json()['csrf_token']}
            assert client.post('/api/v1/auth/logout',headers=headers).status_code==200
        db.commit()
    assert client.post('/oauth/token',data=form).json()=={'error':'invalid_grant'}


def test_expired_access_token(client,mcp_db):
    token=issue(client,grant(client,scope='tasks:read tasks:create workbench:read'))
    assert dispatch(token,'list_my_tasks',{})['ok']
    with mcp_db['factory']() as db:
        key,_=authenticate(db,token,mcp=True)
        key.expires_at='2000-01-01T00:00:00+00:00'
        db.commit()
    with pytest.raises(AppError):
        dispatch(token,'get_workbench',{})


@pytest.mark.asyncio
async def test_mcp_sdk_discovery_and_minimal_scope(client):
    import httpx2
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from task_center.entrypoints.mcp.server import create_mcp_app
    app=FastAPI()
    mcp=create_mcp_app()
    app.mount('/mcp',mcp)
    token=issue(client,grant(client))
    async with mcp.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as http:
            denied=await http.post(RESOURCE+'/')
            assert denied.status_code==401 and denied.headers['WWW-Authenticate']==oauth.challenge()
            http.headers['Authorization']='Bearer '+token
            cleartext=await http.post(RESOURCE.replace('https:','http:')+'/')
            assert cleartext.status_code==401
            async with streamable_http_client(RESOURCE+'/',http_client=http) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    tools=await session.list_tools()
                    names={tool.name for tool in tools.tools}
                    assert names=={'get_workbench','get_task_form_options','create_task_intent'}
                    for name,args in [('get_task_confirmation',{'intent_id':'a'*64}), ('platform_catalog',{})]:
                        denied=await session.call_tool(name,args)
                        assert denied.is_error and denied.structured_content['code']=='FORBIDDEN'
                    denied=await session.call_tool('get_today_plan',{})
                    assert denied.is_error and denied.structured_content['code']=='FORBIDDEN'
                    workbench=await session.call_tool('get_workbench',{'view':'execute'})
                    assert not workbench.is_error
                    assert workbench.structured_content['data']['counts']['all']==0


def test_configuration_change_also_invalidates_unconfirmed_intent(client,mcp_db,monkeypatch):
    from task_center.workbench import read_intent
    from test_mcp import published_task
    task=published_task(mcp_db,human_confirm=False)
    token=issue(client,grant(client))
    intent=dispatch(token,'create_task_intent',dict(task_id=task['id'],action='authorize',
                    expected_version=task['version'],request_id='new'))['data']
    monkeypatch.delenv(CLIENTS)
    with mcp_db['factory']() as db, pytest.raises(AppError):
        read_intent(intent['id'],mcp_db['alice'],db)


def test_downgrade_disables_oauth_keys_only(tmp_path):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import MetaData, Table, create_engine, select
    from sqlalchemy.orm import Session
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/oauth-migration.sqlite3')
    command.upgrade(cfg,'0029')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    # 0029 没有 0038 的 all_projects 和 0042 的 gender，使用当时的真实表结构。
    credentials=Table('agent_credentials',MetaData(),autoload_with=engine)
    users=Table('users',MetaData(),autoload_with=engine)
    with Session(engine) as db:
        db.execute(users.insert().values(id='u',name='用户',password_hash='hash',role='member',active=True))
        db.flush()
        for kid in ('oauth_test','regular'):
            db.execute(credentials.insert().values(id=kid,name='测试',user_id='u',token_hash=kid,project_ids=[],
                scopes=['workbench:read'],created_by='u',active=True,task_types=[],source_file_ids=[],
                created_at='2026-01-01',expires_at='2099-01-01'))
        db.flush()
        db.add(OAuthGrant(code_hash='digest',client_id='demo',redirect_uri=CALLBACK,resource=RESOURCE,
                          challenge='challenge',user_id='u',session_hash='hash',scopes=['workbench:read'],
                          projects=['p1'],expires_at='2000-01-01',credential_id='oauth_test'))
        db.commit()
    command.downgrade(cfg,'0028')
    command.upgrade(cfg,'0029')
    with Session(engine) as db:
        assert dict(db.execute(select(credentials.c.id,credentials.c.active)).all())=={
            'oauth_test':False, 'regular':True}
    engine.dispose()


@pytest.mark.parametrize('change',['project','account','client'])
def test_grant_rechecks_current_access_after_issuance(client,mcp_db,monkeypatch,change):
    from task_center.models import User
    from test_mcp import published_task
    published_task(mcp_db,human_confirm=False)
    token=issue(client,grant(client))
    assert dispatch(token,'get_workbench',{})['data']['counts']['all']==1
    with mcp_db['factory']() as db:
        if change=='project':
            db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='alice')))
        elif change=='account':
            db.get(User,'alice').active=False
        else:
            monkeypatch.setenv(CLIENTS,json.dumps({'another':[CALLBACK]}))
        db.commit()
    if change=='project':
        assert dispatch(token,'get_workbench',{})['data']['items']==[]
    else:
        with pytest.raises(AppError) as error:
            dispatch(token,'get_workbench',{})
        assert error.value.status==401
