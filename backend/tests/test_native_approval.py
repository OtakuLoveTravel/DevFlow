import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import Project, Task
from task_center.native_approval import register, router
from test_mcp import mcp_db, new_draft, published_task
from test_plugin_workbench import board, intent


@pytest.fixture
def native(mcp_db, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://tasks.example.test')
    app=FastAPI()
    app.include_router(router)
    from task_center.api import router as auth_router
    from task_center.plugin_pairing import router as pairing_router
    app.include_router(auth_router)
    app.include_router(pairing_router)

    @app.exception_handler(AppError)
    async def app_error(request, exc):
        return JSONResponse({'code':exc.code},status_code=exc.status)

    with TestClient(app,base_url='https://tasks.example.test') as client:
        yield client


def test_native_approval_requires_matching_signature_and_is_single_use(native,mcp_db):
    task=published_task(mcp_db,human_confirm=False)
    private=ec.generate_private_key(ec.SECP256R1())
    pub=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex()
    with mcp_db['factory']() as db:
        key=issue_credential(db,mcp_db['alice'],dict(name='DevFlow · codex',user_id='alice',project_ids=['p1'],
                           scopes=['tasks:read','workbench:read']),paired=True)
        register(db,key['id'],pub)
        db.commit()
    token=key['token']
    headers={'Authorization':'Bearer '+token}
    before=next(r for r in board(token)['items'] if r['id']==task['id'])
    prepared=intent(token,before,'authorize')
    common=dict(kind='task',intent_id=prepared['id'],decision={'ai_instructions':'仅处理验收测试'})
    base='/plugin-approval'
    challenge=native.post(base+'/challenge',json=common,headers=headers)
    assert challenge.status_code==200,challenge.text
    data=challenge.json()
    signature=private.sign(data['message'].encode(),ec.ECDSA(hashes.SHA256())).hex()
    wrong=native.post(base+'/confirm',json={**common,'nonce':data['nonce'],'signature':signature,
                      'decision':{'ai_instructions':'修改范围'}},headers=headers)
    assert wrong.status_code==409
    with mcp_db['factory']() as db:
        assert not db.get(Task,task['id']).ai_execution_confirmed
    forged=ec.generate_private_key(ec.SECP256R1()).sign(data['message'].encode(),ec.ECDSA(hashes.SHA256())).hex()
    assert native.post(base+'/confirm',json={**common,'nonce':data['nonce'],'signature':forged},headers=headers).status_code==403
    good={**common,'nonce':data['nonce'],'signature':signature}
    assert native.post(base+'/confirm',json=good,headers=headers).status_code==200
    assert native.post(base+'/confirm',json=good,headers=headers).status_code in (409,410)
    with mcp_db['factory']() as db:
        current=db.get(Task,task['id'])
        assert current.ai_execution_confirmed and current.ai_instructions=='仅处理验收测试'


def test_native_approval_applies_batch_and_workspace_only_after_signing(native,mcp_db,monkeypatch):
    private=ec.generate_private_key(ec.SECP256R1())
    pub=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex()
    with mcp_db['factory']() as db:
        key=issue_credential(db,mcp_db['admin'],dict(name='DevFlow · codex',user_id='admin',project_ids=['p1'],
                                scopes=['tasks:read','workbench:read','tasks:manage','tasks:write','workspace:read']),
                                paired=True,workspace_read=True)
        register(db,key['id'],pub)
        db.commit()
    token=key['token']
    headers={'Authorization':'Bearer '+token}
    draft=new_draft(mcp_db,title='合成待发布草稿', assignee_id='alice', acceptor_id='admin',
                   acceptance_criteria='合成验收', deliverable='合成文件', due_date='2026-12-31')
    batch=dispatch(token,'create_batch_publish_intent',dict(tasks=[dict(id=draft['id'],expected_version=draft['version'])],
                   request_id='native-batch'))['data']
    workspace=dispatch(token,'prepare_workspace_change',dict(action='rename_project',project_id='p1',target_id='p1',
                       expected='项目一',value='合成新项目名',request_id='native-workspace'))['data']
    for body in (dict(kind='batch',intent_id=batch['id']),dict(kind='workspace',intent_id=workspace['url'].rsplit('/',1)[-1])):
        wrapped=native.post('/plugin-approval/challenge',json=body,headers=headers)
        assert wrapped.status_code==200,wrapped.text
        data=wrapped.json()
        signature=private.sign(data['message'].encode(),ec.ECDSA(hashes.SHA256())).hex()
        assert native.post('/plugin-approval/confirm',json={**body,'nonce':data['nonce'],'signature':signature},headers=headers).status_code==200
    with mcp_db['factory']() as db:
        assert db.get(Task,draft['id']).status=='todo'
        assert db.get(Project,'p1').name=='合成新项目名'
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://192.168.1.105:8000')
    assert native.post('/plugin-approval/challenge',json={'kind':'batch','intent_id':batch['id']},headers=headers).status_code==403


def test_registration_occurs_only_for_opted_in_browser_pairing(native,mcp_db):
    from task_center.native_approval import enrolled
    private=ec.generate_private_key(ec.SECP256R1())
    pub=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint).hex()
    api='/api/v1/plugin-pairing'
    login=native.post('/api/v1/auth/login',json={'email':'alice@test.local','password':'Member123!'})
    assert login.status_code==200
    browser={'x-csrf-token':login.json()['csrf_token']}
    for consent in (False,True):
        response=native.post(api+'/start',json={'client':'codex','native_approval_key':pub})
        assert response.status_code==200
        grant=response.json()
        path=api+'/'+grant['id']
        assert native.get(path).json()['native_approval'] is True
        data={'project_ids':['p1'],'can_create':False,'trust_http':False,'can_confirm_natively':consent}
        assert native.post(path+'/approve',json=data).status_code==403
        assert native.post(path+'/approve',json=data,headers=browser).status_code==200
        response=native.post(api+'/poll',json={k:grant[k] for k in ('id','device_code')})
        assert response.status_code==200 and response.json()['status']=='connected',response.text
        with mcp_db['factory']() as db:
            assert enrolled(db,db.get(AgentCredential,response.json()['credential_id'])) is consent

def test_lan_http_pairing_and_signed_confirmation_without_enabling_public_http(native,mcp_db,monkeypatch):
    import hashlib
    lan='http://192.168.1.105:8000'
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL',lan)
    private=ec.generate_private_key(ec.SECP256R1())
    raw=private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    fingerprint=hashlib.sha256(raw).hexdigest()[:24]
    api=lan+'/api/v1/plugin-pairing'
    login=native.post(lan+'/api/v1/auth/login',json={'email':'alice@test.local','password':'Member123!'})
    assert login.status_code==200
    headers={'x-csrf-token':login.json()['csrf_token']}
    start=native.post(api+'/start',json={'client':'codex','native_approval_key':raw.hex()})
    assert start.status_code==200,start.text
    grant=start.json();url=api+'/'+grant['id']
    assert native.get(url).json()['native_approval_fingerprint']==fingerprint
    payload={'project_ids':['p1'],'can_create':False,'can_confirm_natively':True,
             'native_approval_fingerprint':fingerprint,'trust_http':True}
    assert native.post(url+'/approve',json={**payload,'trust_http':False},headers=headers).status_code==403
    assert native.post(url+'/approve',json={**payload,'native_approval_fingerprint':'0'*24},headers=headers).status_code==403
    assert native.post(url+'/approve',json=payload,headers=headers).status_code==200
    connected=native.post(api+'/poll',json={name:grant[name] for name in ('id','device_code')}).json()
    token=connected['token']
    published_task(mcp_db,human_confirm=False)
    row=board(token)['items'][0]
    grant=intent(token,row,'authorize')
    operation={'kind':'task','intent_id':grant['id'],'decision':{'ai_instructions':'仅在合成任务上验证'}}
    bearer={'Authorization':'Bearer '+token}
    path='/plugin-approval'
    assert native.post(path+'/challenge',json=operation,headers=bearer).status_code==403
    assert native.post(lan+path+'/challenge',json=operation,headers={**bearer,'Origin':'https://somewhere.invalid'}).status_code==403
    data=native.post(lan+path+'/challenge',json=operation,headers=bearer).json()
    signature=private.sign(data['message'].encode(),ec.ECDSA(hashes.SHA256())).hex()
    assert native.post(lan+path+'/confirm',json={**operation,'nonce':data['nonce'],'signature':signature},headers=bearer).status_code==200
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://example.com:8000')
    assert native.post('http://example.com:8000/api/v1/plugin-pairing/start',
                       json={'client':'codex','native_approval_key':raw.hex()}).status_code==403
