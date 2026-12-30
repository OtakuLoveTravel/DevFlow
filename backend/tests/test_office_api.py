from fastapi.testclient import TestClient
import pytest

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.main import app
from test_mcp import mcp_db, published_task
from test_plugin_pairing import login


def test_office_environment_requires_login_and_ignores_browser_city(mcp_db, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_OFFICE_CITY', '测试城市')
    monkeypatch.setenv('TASK_CENTER_OFFICE_LOCATION', '30.66,104.07,Asia/Shanghai')
    monkeypatch.setenv('TASK_CENTER_OFFICE_WEATHER', 'off')
    client = TestClient(app)
    url = '/api/v1/office/environment'
    assert client.get(url).status_code == 401
    login(client)
    response = client.get(url, params={'city': '另一城市'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert response.json()['city'] == '测试城市'
    assert response.json()['timezone'] == 'Asia/Shanghai'
    assert response.json()['weather'] is None


def test_office_requires_login_and_respects_project(mcp_db):
    task = published_task(mcp_db)
    client = TestClient(app)
    url = '/api/v1/team-flow'
    assert client.get(url).status_code == 401
    login(client)
    response = client.get(url, params={'project_id': 'p1'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    desk = next(d for d in response.json()['desks'] if d['id'] == 'alice')
    assert task['id'] in {t['id'] for t in desk['queue']}
    assert not desk['complete']
    assert next(t for t in desk['queue'] if t['id'] == task['id'])['execution'] == {'state': 'unknown'}
    for other in response.json()['desks']:
        if other['id'] != 'alice':
            assert 'execution' not in str(other)
    assert client.get(url, params={'project_id': 'p2'}).status_code == 403


def test_office_mcp_read_requires_scope_project_and_type(mcp_db):
    task = published_task(mcp_db)
    def query(token, project='p1'):
        return dispatch(token, 'get_team_flow', {'project_id': project})['data']

    def key(types):
        with mcp_db['factory']() as db:
            return issue_credential(db, mcp_db['admin'], dict(
                name='office', user_id='admin', project_ids=['p1'],
                scopes=['tasks:manage','tasks:read'], task_types=types))['token']
    with pytest.raises(AppError) as exc:
        query(mcp_db['token'])
    assert exc.value.status == 403
    token = key([])
    assert task['id'] in str(query(token))
    assert task['id'] not in str(query(key(['bug'])))
    with pytest.raises(AppError) as exc:
        query(token, 'p2')
    assert exc.value.status == 403


def test_plugin_office_keeps_task_history_separate_from_disabled_desks(mcp_db):
    from task_center.models import User
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        token = issue_credential(db, mcp_db['admin'], dict(
            name='office', user_id='admin', project_ids=['p1'],
            scopes=['tasks:manage', 'tasks:read']))['token']
        db.get(User, 'alice').active = False
        db.commit()
    for params in ({}, {'task_id': task['id']}):
        result = dispatch(token, 'get_team_flow', dict(project_id='p1', **params))['data']
        assert 'alice' not in {desk['id'] for desk in result['desks']}
        assert all('profile' not in desk for desk in result['desks'])
        assert result['history_people'] == [{'id': 'alice', 'name': '成员甲'}]
        assert [node['id'] for node in result['nodes']] == [task['id']]


def test_mcp_scope_bound_flow_cursor_and_node(mcp_db):
    task = published_task(mcp_db)
    def issue():
        with mcp_db['factory']() as db:
            return issue_credential(db, mcp_db['admin'], dict(
                name='office', user_id='admin', project_ids=['p1'],
                scopes=['tasks:manage','tasks:read']))['token']
    token = issue()
    snap = dispatch(token, 'get_team_flow', {'project_id':'p1'})['data']
    args = {'run_id':'p1','cursor':snap['cursor']}
    delta = dispatch(token, 'list_flow_events', args)['data']
    assert task['id'] in delta['visible_ids']
    node = dispatch(token, 'get_node_activity', {'project_id':'p1','run_id':task['id'],'node_id':task['id']})['data']
    assert node['id'] == task['id']
    with pytest.raises(AppError) as exc:
        dispatch(issue(), 'list_flow_events', args)
    assert exc.value.code == 'CURSOR_EXPIRED'
