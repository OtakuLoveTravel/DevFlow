"""用真实配对凭据和进程内 MCP SDK 验证工具契约，不启动宿主。"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from task_center.agent_plugins import CLIENTS
from task_center.entrypoints.mcp.server import create_mcp_app
from task_center.entrypoints.mcp.service import issue_credential
from task_center.models import Task
from test_mcp import mcp_db, published_task
from test_plugin_pairing import APPROVAL, client, login, poll, start


@asynccontextmanager
async def session_for(token, protocol="2025-11-25"):
    service = create_mcp_app()
    app = FastAPI()
    app.mount('/mcp', service)
    async with service.session_manager.run(), httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), headers={'Authorization': f'Bearer {token}'},
    ) as http:
        async with streamable_http_client('http://testserver/mcp/', http_client=http) as streams:
            async with ClientSession(*streams) as session:
                if protocol == "2026-07-28":
                    await session.discover()
                else:
                    await session.initialize()
                assert session.protocol_version == protocol
                yield session


@pytest.mark.asyncio
@pytest.mark.parametrize('package,host', [
    ('codex.zip', 'codex'), ('claude.mcpb', 'claude'),
    ('codebuddy-ide.zip', 'codebuddy-ide'), ('codebuddy.zip', 'codebuddy'),
    ('cursor.zip', 'cursor'),
])
@pytest.mark.parametrize("protocol", ["2025-11-25", "2026-07-28"])
async def test_paired_plugin_uses_personal_workbench(client, mcp_db, package, host, protocol):
    assert CLIENTS[package] == host
    task = published_task(mcp_db)
    path, payload, _ = start(client, host)
    client.post(path + '/approve', headers=login(client), json=APPROVAL).raise_for_status()
    async with session_for(poll(client, payload)['token'], protocol) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        assert 'get_team_flow' not in tools
        assert tools['get_workbench'].annotations.read_only_hint
        denied = await session.call_tool('get_team_flow', {'project_id': 'p1'})
        assert denied.is_error and denied.structured_content['code'] == 'FORBIDDEN'
        assert task['id'] not in str(denied)
        result = await session.call_tool('get_workbench', {'view': 'execute', 'limit': 20})
        assert not result.is_error
        assert [row['id'] for row in result.structured_content['data']['items']] == [task['id']]


@pytest.mark.asyncio
@pytest.mark.parametrize('read', [False, True])
async def test_team_flow_discovery_requires_read_in_addition_to_manage(mcp_db, read):
    task = published_task(mcp_db)
    scopes = ['tasks:manage', 'tasks:read'] if read else ['tasks:manage']
    with mcp_db['factory']() as db:
        key = issue_credential(db, mcp_db['admin'], dict(
            name='团队只读工具测试', user_id='admin', project_ids=['p1'], scopes=scopes))
    async with session_for(key['token']) as session:
        tools = {t.name: t for t in (await session.list_tools()).tools}
        result = await session.call_tool('get_team_flow', {'project_id': 'p1'})
        if not read:
            assert 'get_team_flow' not in tools
            assert result.is_error and result.structured_content['code'] == 'FORBIDDEN'
            return
        tool = tools['get_team_flow']
        assert tool.annotations.read_only_hint
        assert tool.input_schema['required'] == ['project_id']
        assert set(tool.input_schema['properties']) == {'project_id','task_id'}
        assert tool.input_schema['additionalProperties'] is False
        assert not result.is_error
        desks = result.structured_content['data']['desks']
        alice = next(d for d in desks if d['id'] == 'alice')
        assert task['id'] in {row['id'] for row in alice['queue']}
        focused = await session.call_tool('get_team_flow', {'project_id': 'p1', 'task_id': task['id']})
        assert not focused.is_error and task['id'] in str(focused.structured_content['data'])
        invalid = await session.call_tool('get_team_flow', {'project_id': 'p1', 'status': 'completed'})
        assert invalid.is_error
        with mcp_db['factory']() as db:
            saved = db.get(Task, task['id'])
            assert (saved.version, saved.status) == (task['version'], task['status'])
