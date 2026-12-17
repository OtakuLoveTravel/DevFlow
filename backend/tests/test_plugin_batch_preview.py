"""批量预检必须无写入，且逐项执行真实管理权限与版本检查。"""
import pytest

from test_mcp import mcp_db, new_draft, published_task
from test_mcp_member_actions import call, grant
from task_center.core.errors import AppError
from task_center.models import Task
from task_center.services import TaskService

NAME = 'preview_selected_task_drafts'


def selected(task):
    return dict(id=task['id'], expected_version=task['version'])


def test_preview_requires_manage_scope_and_never_publishes(mcp_db):
    one = new_draft(mcp_db, title='草稿一', human_confirm=False)
    two = new_draft(mcp_db, title='草稿二', human_confirm=False)
    with pytest.raises(AppError) as error:
        call(mcp_db, NAME, tasks=[selected(one)])
    assert error.value.code == 'FORBIDDEN'
    grant(mcp_db)
    result = call(mcp_db, NAME, tasks=[selected(two), selected(one)])
    assert result['action'] == 'publish' and result['requires_confirmation']
    assert result['count'] == 2
    assert [item['id'] for item in result['items']] == [two['id'], one['id']]
    with mcp_db['factory']() as db:
        assert [(db.get(Task, row['id']).status, db.get(Task, row['id']).version) for row in [one, two]] == [
            ('draft', row['version']) for row in [one, two]
        ]


def test_preview_rejects_mixed_unauthorized_stale_duplicate_or_published(mcp_db):
    grant(mcp_db)
    allowed = new_draft(mcp_db, title='有权草稿', human_confirm=False)
    with mcp_db['factory']() as db:
        forbidden = TaskService(db, mcp_db['admin']).create_task({
            'title': '无权草稿', 'project_id': 'p1', 'owner_team_id': 'team1', 'type': 'development',
        })
    published = published_task(mcp_db, title='已发布任务')
    a = selected(allowed)
    for tasks, codes in (
        ([a, selected(forbidden)], ('FORBIDDEN', 'NOT_FOUND')),
        ([a, dict(selected(allowed), expected_version=allowed['version'] + 1, id=allowed['id'])], ('VALIDATION_ERROR',)),
        ([dict(a, expected_version=allowed['version'] + 1)], ('VERSION_CONFLICT',)),
        ([a, selected(published)], ('INVALID_TRANSITION',)),
    ):
        with pytest.raises(AppError) as error:
            call(mcp_db, NAME, tasks=tasks)
        assert error.value.code in codes
    with mcp_db['factory']() as db:
        assert db.get(Task, allowed['id']).status == 'draft'


from test_api import api_ctx, make_task
from test_plugin_pairing import APPROVAL, client as pairing_client, login as pair_login, poll, start


def test_browser_batch_confirmation_is_csrf_owner_bound_atomic_and_idempotent(api_ctx,monkeypatch):
    from urllib.parse import urlsplit
    from task_center.core import database
    from task_center.core.security import principal_for_user
    from task_center.entrypoints.mcp.models import AgentCredential
    from task_center.entrypoints.mcp.service import dispatch,issue_credential
    from task_center.models import User
    client,login,factory,_=api_ctx
    monkeypatch.setattr(database,'SessionLocal',factory)
    login('admin')
    one,two,three=make_task(client),make_task(client),make_task(client)
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'))
        cred=issue_credential(db,actor,dict(name='批量测试',user_id='admin',project_ids=['project'],scopes=['tasks:read','tasks:manage']))
    def prepare(rows,req):
        return dispatch(cred['token'],'create_batch_publish_intent',
                        dict(tasks=[selected(r) for r in rows],request_id=req))['data']
    receipt=prepare([one,two],'repeat')
    assert prepare([one,two],'repeat')==receipt
    stale=urlsplit(prepare([one,three],'stale')['url']).path
    path=urlsplit(receipt['url']).path
    assert client.get(path).status_code==200
    page=client.get(path)
    assert '确认批量发布 2' in page.text
    assert "frame-ancestors 'none'" in page.headers['Content-Security-Policy']
    csrf=client.headers.pop('x-csrf-token')
    assert client.post(path).json()['code']=='CSRF_INVALID'
    client.headers['x-csrf-token']=csrf
    login('bob');assert client.get(path).status_code==404
    assert client.post(path).status_code==404
    login('admin')
    assert client.post(path,headers={'sec-fetch-site':'cross-site'}).status_code==403
    with factory() as db:
        db.get(Task,three['id']).version+=1
        db.commit()
    assert client.post(stale).json()['code']=='VERSION_CONFLICT'
    with factory() as db:
        assert [db.get(Task,t['id']).status for t in (one,two,three)]==['draft']*3
    with factory() as db:
        key=db.get(AgentCredential,cred['id']);key.scopes=['tasks:read'];db.commit()
    assert client.post(path).status_code==403
    with factory() as db:
        key=db.get(AgentCredential,cred['id']);key.scopes=['tasks:read','tasks:manage'];db.commit()
    assert client.post(path).json()=={'completed':True,'published':2}
    assert client.post(path).json()=={'completed':True,'published':2}
    with factory() as db:
        assert [db.get(Task,t['id']).status for t in (one,two,three)]==['todo','todo','draft']


def test_self_paired_codex_without_execution_scope_can_prepare_but_not_publish(mcp_db,pairing_client):
    from task_center.entrypoints.mcp.service import authenticate, dispatch, tool_visible
    task = new_draft(mcp_db, title='插件草稿', human_confirm=False)
    path,payload,_=start(pairing_client)
    headers=pair_login(pairing_client)
    assert pairing_client.post(path+'/approve',headers=headers,
                                   json={**APPROVAL,'can_read_workspace': True}).status_code==200
    token=poll(pairing_client,payload)['token']
    with mcp_db['factory']() as db:
        key,_=authenticate(db,token)
        assert 'tasks:manage' not in key.scopes and 'workbench:execute' not in key.scopes
        assert tool_visible(NAME,key) and tool_visible('create_batch_publish_intent',key)
        assert not tool_visible('publish_task',key)
    assert dispatch(token,NAME,{'tasks':[selected(task)]})['data']['count']==1
    result=dispatch(token,'create_batch_publish_intent',{'tasks':[selected(task)],'request_id':'self-paired'})['data']
    assert result['url'].startswith('https://tasks.example.test/devflow-batch-publish/')
    with pytest.raises(AppError) as error:
        dispatch(token,'publish_task',{'task_id':task['id'],'expected_version':task['version'],'request_id':'not-allowed'})
    assert error.value.code=='FORBIDDEN'
    with mcp_db['factory']() as db:
        assert db.get(Task,task['id']).status=='draft'
