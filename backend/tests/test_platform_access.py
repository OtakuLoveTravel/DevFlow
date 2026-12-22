"""平台授权始终属于本人，不随原任务令牌的 scope 或管理员代发自动开放。"""
import pytest
from sqlalchemy import delete, select

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import authenticate, dispatch, issue_credential, tool_visible, update_credential_scopes
from task_center.models import ProjectMember, User
from test_plugin_pairing import client, login, start, poll
from test_mcp import mcp_db


def own(context, who='alice', **overrides):
    with context['factory']() as db:
        return issue_credential(db, context[who], dict({
            'name': '本人平台连接', 'user_id': who, 'project_ids': [], 'scopes': ['platform:account'],
            'account_access': True, 'expires_in_days': 30}, **overrides))


def test_access_cannot_be_granted_to_other_identities_or_restricted_tokens(mcp_db):
    with mcp_db['factory']() as db:
        key = db.get(AgentCredential, mcp_db['credential_id'])
        assert not tool_visible('platform_catalog', key)
        with pytest.raises(AppError):
            update_credential_scopes(db, mcp_db['admin'], key.id, {
                'expected_scopes': key.scopes, 'scopes': key.scopes + ['platform:account']})
        db.rollback()
    with pytest.raises(AppError) as denied:
        dispatch(mcp_db['token'], 'platform_catalog', {})
    assert denied.value.status == 403
    for data in [dict(user_id='alice'), dict(account_access=False), dict(task_types=['development']),
                 dict(project_ids=['p1']), dict(source_file_ids=['file'])]:
        with pytest.raises(AppError):
            own(mcp_db, 'admin', **data)
    result = own(mcp_db)
    assert result['all_projects'] and result['scopes'] == ['platform:account']
    with mcp_db['factory']() as db:
        key, actor = authenticate(db, result['token'], mcp=True)
        assert actor.id == 'alice' and set(actor.project_ids) == {'p1'}
        assert tool_visible('platform_catalog', key)
        assert not tool_visible('list_tasks', key)
        user = db.get(User, 'alice')
        user.active = False
        db.commit()
    with pytest.raises(AppError) as disabled:
        dispatch(result['token'], 'platform_catalog', {})
    assert disabled.value.status == 401


@pytest.mark.parametrize('kind', ['codex','claude','codebuddy','codebuddy-ide','cursor'])
def test_bound_pairing_all_clients_and_no_projects(mcp_db, client, kind):
    with mcp_db['factory']() as db:
        db.execute(delete(ProjectMember).where(ProjectMember.user_id=='alice'))
        db.commit()
    headers = login(client)
    path, code, _ = start(client, kind)
    data = dict(project_ids=[], all_projects=True, can_create=False, can_platform=True, trust_http=False)
    bad = client.post(path+'/approve', json={**data,'project_ids':['p1']}, headers=headers)
    assert bad.status_code == 422
    approved = client.post(path+'/approve', json=data, headers=headers)
    assert approved.status_code == 200, approved.text
    result = poll(client, code)
    assert result['status'] == 'connected'
    with mcp_db['factory']() as db:
        key, actor = authenticate(db, result['token'], mcp=True)
        assert actor.id == 'alice' and not actor.project_ids
        assert key.scopes == ['platform:account'] and key.created_by == actor.id
    assert dispatch(result['token'], 'platform_catalog', {})['data']['account']['id'] == 'alice'


def test_explicit_codex_combination_keeps_existing_tools(mcp_db, client):
    headers = login(client)
    path, code, _ = start(client)
    response = client.post(path+'/approve', json=dict(project_ids=[],all_projects=True, can_create=True,
        can_dispatch=True,can_work=True,can_platform=True,trust_http=False), headers=headers)
    assert response.status_code == 200
    token = poll(client,code)['token']
    with mcp_db['factory']() as db:
        key, _ = authenticate(db, token, mcp=True)
        assert tool_visible('platform_execute',key)
        assert tool_visible('get_workbench',key) and 'workbench:execute' in key.scopes


def test_viewer_only_consent_cannot_provision_a_task_agent(mcp_db,client):
    with mcp_db['factory']() as db:
        db.get(User,'alice').role='viewer'
        db.commit()
    headers=login(client)
    path, code, _=start(client)
    data=dict(project_ids=[],all_projects=True,can_create=False,can_platform=True,trust_http=False)
    assert client.post(path+'/approve',headers=headers,json=dict(data,can_create=True,can_work=True,can_dispatch=True)).status_code==403
    assert client.post(path+'/approve',headers=headers,json=data).status_code==200
    token=poll(client,code)['token']
    with mcp_db['factory']() as db:
        key, actor=authenticate(db,token,mcp=True)
        assert actor.role=='viewer' and key.scopes==['platform:account']
    menu=dispatch(token,'platform_catalog',{})['data']['pages']
    assert {'/organization','/branches','/feature-01'} <= set(menu)
    assert not {'/automation','/feature-06','/assistant'} & set(menu)
    assert menu['/feature-01'] == '连接插件'
    with pytest.raises(AppError):
        dispatch(token,'create_task',{'request_id':'no','title':'x','project_id':'p1','owner_team_id':'team1'})
