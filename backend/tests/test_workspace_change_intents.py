from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy import select

from task_center.api import router as web_router
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.api import router as mcp_router
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.integrations.records import Setting
from task_center.models import Project
from test_mcp import mcp_db


def test_workspace_intent_review_only_owner_csrf_and_single_use(mcp_db, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://testserver')
    app=FastAPI()
    app.include_router(web_router)
    app.include_router(mcp_router)

    @app.exception_handler(AppError)
    async def errors(request,e):
        return JSONResponse({'code':e.code},status_code=e.status)

    with mcp_db['factory']() as db:
        key=issue_credential(db,mcp_db['admin'],dict(name='DevFlow · codex',user_id='admin',
            scopes=['workspace:read','tasks:read','workbench:read','tasks:write'],project_ids=['p1']),paired=True,workspace_read=True)

    args=dict(action='rename_project',project_id='p1',target_id='p1',expected='项目一',
              value='新项目 <script>',request_id='rename-1')
    intent=dispatch(key['token'],'prepare_workspace_change',args)['data']
    assert dispatch(key['token'],'prepare_workspace_change',args)['data']==intent
    assert intent['url'].startswith('https://testserver/api/v1/workspace-change/')
    with mcp_db['factory']() as db:
        assert db.get(Project,'p1').name=='项目一'
    with TestClient(app,base_url='https://testserver') as client:
        assert client.post(intent['url'],headers={'Authorization':'Bearer '+key['token']}).status_code==401
        login=client.post('/api/v1/auth/login',json={'email':'alice@test.local','password':'Member123!'}).json()
        assert client.get(intent['url']).status_code==404
        assert client.post(intent['url'],headers={'x-csrf-token':login['csrf_token']}).status_code==404
        login=client.post('/api/v1/auth/login',json={'email':'admin@test.local','password':'Admin123!'}).json()
        view=client.get(intent['url'])
        assert view.status_code==200 and '新项目 &lt;script&gt;' in view.text and '新项目 <script>' not in view.text
        assert view.headers['cache-control']=='no-store'
        assert client.post(intent['url']).status_code==403
        headers={'x-csrf-token':login['csrf_token']}
        assert client.post(intent['url'],headers=headers).json()['ok']
        assert client.post(intent['url'],headers=headers).status_code==404
    with mcp_db['factory']() as db:
        assert db.get(Project,'p1').name=='新项目 <script>'
        assert not db.scalar(select(Setting.key).where(Setting.key.startswith('workspace_intent:')))

def test_timeout_settings_preserve_hidden_config_and_refuse_agent_apply(mcp_db):
    import pytest
    from task_center.core.security import Principal
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.workspace_changes import apply_confirmed

    with mcp_db['factory']() as db:
        admin=mcp_db['admin']
        key=issue_credential(db,admin,dict(name='DevFlow · codex',user_id='admin',project_ids=[],
            scopes=['workspace:read','tasks:read','workbench:read','workbench:execute','tasks:write','tasks:claim','results:submit']),
            paired=True,workspace_read=True,interactive=True,all_projects=True)
        credential=db.get(AgentCredential,key['id'])
        config={'timeout_seconds':60,'providers':[{'name':'openai','api_key_file':'/secret/location'}]}
        db.add(Setting(key='model_config',value=config))
        db.commit()
        args=dict(action='set_model_timeout',project_id='p1',target_id='model_config',expected=60,value=75)
        forged=Principal(admin.id,admin.role,admin.name,agent_id=key['id'])
        with pytest.raises(AppError):
            apply_confirmed(db,credential,forged,args)
        assert dispatch(key['token'],'get_workspace_settings',{'project_id':'p1'})['data']=={'timeout_seconds':60}
        apply_confirmed(db,credential,admin,args)
        db.flush()
        assert db.get(Setting,'model_config').value=={**config,'timeout_seconds':75}
        with pytest.raises(AppError) as rejected:
            apply_confirmed(db,credential,admin,args)
        assert rejected.value.code=='VERSION_CONFLICT'
