"""Official MCP SDK Streamable HTTP transport, mounted at /mcp.

The application lifespan must enter ``app.session_manager.run()`` once.
"""
from __future__ import annotations

import json
import logging
import os
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from task_center.core import database
from task_center.core.errors import AppError
from .service import TOOL_SCOPE, authenticate, dispatch, token_digest
from .tools import TOOL_DESCRIPTIONS, TOOL_SCHEMAS

logger = logging.getLogger(__name__)


def bearer(headers):
    value = headers.get('authorization', '')
    if not value.lower().startswith('bearer '):
        return ''
    return value[7:].strip()


async def _list_tools(ctx, params):
    token = bearer(ctx.request.headers) if ctx.request else ''
    def read():
        with database.SessionLocal() as db:
            credential, _ = authenticate(db, token)
            return set(credential.scopes)
    scopes = await anyio.to_thread.run_sync(read)
    return types.ListToolsResult(tools=[types.Tool(name=name, description=TOOL_DESCRIPTIONS[name], inputSchema=schema, annotations=types.ToolAnnotations(readOnlyHint=name not in {'create_task', 'draft_tasks', 'update_task', 'claim_task', 'renew_claim', 'release_claim', 'update_progress', 'change_task_status', 'log_work', 'prepare_upload', 'complete_upload', 'submit_result'}, destructiveHint=False, idempotentHint=True, openWorldHint=False)) for name, schema in TOOL_SCHEMAS.items() if TOOL_SCOPE[name] in scopes])


async def _call_tool(ctx, params):
    token = bearer(ctx.request.headers) if ctx.request else ''
    try:
        result = await anyio.to_thread.run_sync(lambda: dispatch(token, params.name, params.arguments or {}))
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result)
    except AppError as error:
        result = {'ok': False, 'code': error.code, 'message': str(getattr(error, 'message', error)), 'request_id': (params.arguments or {}).get('request_id'), 'retryable': error.code in ('STORAGE_BUSY', 'RATE_LIMITED'), 'details': getattr(error, 'details', None)}
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result, isError=True)
    except Exception:
        logger.exception('MCP tool failure: %s', params.name)
        result = {'ok': False, 'code': 'INTERNAL_ERROR', 'message': '服务处理失败，请凭 request_id 查询日志', 'request_id': (params.arguments or {}).get('request_id'), 'retryable': False}
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result, isError=True)


def get_mcp_server():
    return Server('研发任务中心', version='1.0.0', instructions='只操作明确授权的任务。更新前读取 version；写入传唯一 request_id。执行前领取租约；成果用 submit_result 送验。新增仅产生草稿，不自行发布、验收、改派、合并或部署。', on_list_tools=_list_tools, on_call_tool=_call_tool, get_tool_input_schema=TOOL_SCHEMAS.get)


class AuthenticatedMCPApp:
    def __init__(self):
        self.mcp_server = get_mcp_server()
        public_url = os.environ.get('TASK_CENTER_PUBLIC_URL', '')
        hosts = ['127.0.0.1:*', 'localhost:*', '[::1]:*', 'testserver']
        origins = ['http://127.0.0.1:*', 'http://localhost:*']
        if public_url:
            parsed = urlparse(public_url)
            hosts.append(parsed.netloc)
            origins.append(f'{parsed.scheme}://{parsed.netloc}')
        hosts.extend(filter(None, os.environ.get('TASK_CENTER_MCP_ALLOWED_HOSTS', '').split(',')))
        origins.extend(filter(None, os.environ.get('TASK_CENTER_MCP_ALLOWED_ORIGINS', '').split(',')))
        self.session_manager = StreamableHTTPSessionManager(self.mcp_server, stateless=True, json_response=True, security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins), max_request_body_size=1048576)
        self._requests = defaultdict(deque)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        request = Request(scope, receive)
        token = bearer(request.headers)
        try:
            def check():
                with database.SessionLocal() as db:
                    authenticate(db, token)
            await anyio.to_thread.run_sync(check)
        except AppError as error:
            await JSONResponse({'code': error.code, 'message': str(getattr(error, 'message', error))}, status_code=401, headers={'WWW-Authenticate': 'Bearer'})(scope, receive, send)
            return
        key = token_digest(token)
        timestamps = self._requests[key]
        current = time.monotonic()
        while timestamps and timestamps[0] <= current - 60:
            timestamps.popleft()
        if len(timestamps) >= 240:
            await JSONResponse({'code': 'RATE_LIMITED', 'message': '请求过于频繁'}, status_code=429, headers={'Retry-After': '1'})(scope, receive, send)
            return
        timestamps.append(current)
        # Keep the in-memory rate limiter bounded as old credentials expire.
        if len(self._requests) > 10000:
            for old_key in list(self._requests):
                if not self._requests[old_key] or self._requests[old_key][-1] <= current - 60:
                    self._requests.pop(old_key, None)
        await self.session_manager.handle_request(scope, receive, send)


def create_mcp_app():
    return AuthenticatedMCPApp()
