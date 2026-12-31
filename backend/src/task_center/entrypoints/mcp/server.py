"""Official MCP SDK Streamable HTTP transport, mounted at /mcp.

The application lifespan must enter ``app.session_manager.run()`` once.
"""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import os
import time
from uuid import uuid4
from collections import defaultdict, deque
from urllib.parse import urlparse
from pathlib import Path
from mcp.shared.exceptions import MCPError

import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from task_center.core import database
from task_center.core.errors import AppError
from task_center.agent_oauth import challenge, check_transport
from task_center.agent_plugins import VERSION as PLUGIN_VERSION
from .service import load_extensions, tool_visible, WRITE_TOOLS, authenticate, dispatch, token_digest
from .tools import TOOL_DESCRIPTIONS, TOOL_SCHEMAS

logger = logging.getLogger(__name__)


def bearer(headers):
    value = headers.get('authorization', '')
    if not value.lower().startswith('bearer '):
        return ''
    return value[7:].strip()


UI_MIME = 'text/html;profile=mcp-app'
UI_REVISION = '-r' + PLUGIN_VERSION.replace('.', '')
PLATFORM_URI = 'ui://devflow/platform/v1' + UI_REVISION
WORKBENCH = Path(__file__).with_name('workbench.html').read_text(encoding='utf-8')


def _resource_uri(scopes):
    mode = 'drafts' if 'tasks:create' in scopes else 'read'
    if 'workbench:read' in scopes:
        mode += '-dispatch' if 'tasks:dispatch' in scopes else ''
        mode += '-projects' if 'tasks:read' in scopes else ''
        mode += '-work' if 'workbench:execute' in scopes else ''
        return f'ui://devflow/workbench/v2/{mode}{UI_REVISION}'
    return f'ui://devflow/workbench/v1/{mode}{UI_REVISION}'


async def _identity(ctx):
    token = bearer(ctx.request.headers) if ctx.request else ''
    def read():
        with database.SessionLocal() as db:
            credential, _ = authenticate(db, token, mcp=True)
            return credential
    return await anyio.to_thread.run_sync(read)


async def _list_resources(ctx, params):
    credential = await _identity(ctx)
    scopes = set(credential.scopes)
    resources = []
    if scopes.intersection({'workbench:read', 'tasks:read'}):
        resources.append(types.Resource(uri=_resource_uri(scopes), name='DevFlow 我的任务', mimeType=UI_MIME))
    if tool_visible('platform_catalog', credential):
        resources.append(types.Resource(uri=PLATFORM_URI, name='DevFlow 个人工作台', mimeType=UI_MIME))
    return types.ListResourcesResult(resources=resources)


async def _read_resource(ctx, params):
    credential = await _identity(ctx)
    scopes = set(credential.scopes)
    if str(params.uri) in {PLATFORM_URI, 'ui://devflow/platform/v1'} and tool_visible('platform_catalog', credential):
        from task_center.agent_subscription import _plugin_base
        from .platform_catalog import PAGES
        config = json.dumps({'base': _plugin_base(), 'paths': list(PAGES)}).replace('<', r'\u003c')
        html = Path(__file__).with_name('platform.html').read_text(encoding='utf-8')
        return types.ReadResourceResult(contents=[
            types.TextResourceContents(uri=params.uri, mimeType=UI_MIME, text=html.replace('__DEVFLOW_HOST__', config))
        ])
    current = _resource_uri(scopes)
    base = current.removesuffix(UI_REVISION)
    supported = {current, base}
    if 'workbench:read' in scopes:
        supported.update(f'{base}-r21{patch}' for patch in range(1,13))
    if not scopes.intersection({'workbench:read', 'tasks:read'}) or str(params.uri) not in supported:
        raise MCPError(-32002, '工作台资源不存在')
    if 'workbench:read' in scopes:
        from task_center.agent_subscription import _plugin_base
        load_extensions()
        from task_center.native_approval import enrolled
        def native_approval_enabled():
            with database.SessionLocal() as db:
                return enrolled(db,credential)
        native_approval=await anyio.to_thread.run_sync(native_approval_enabled)
        source = Path(__file__).with_name('workbench-v2.html').read_text(encoding='utf-8')
        html = source.replace('__DEVFLOW_HOST__', json.dumps({
            'tools': [n for n in TOOL_SCHEMAS if tool_visible(n, credential)],
            'base': _plugin_base(), 'create': 'tasks:create' in scopes, 'projects':'tasks:read' in scopes,
            'dispatch':'tasks:dispatch' in scopes, 'work':'workbench:execute' in scopes,
            'nativeApproval':native_approval,
        }))
    else:
        html = WORKBENCH.replace('CAN_CREATE', json.dumps('tasks:create' in scopes))
    return types.ReadResourceResult(contents=[
        types.TextResourceContents(uri=params.uri, mimeType=UI_MIME, text=html)
    ])


async def _list_tools(ctx, params):
    credential = await _identity(ctx)
    scopes = set(credential.scopes)
    load_extensions()
    tools = []
    can_relay = tool_visible('claim_codex_relay', credential)
    for name, schema in TOOL_SCHEMAS.items():
        if not tool_visible(name, credential):
            continue
        description = TOOL_DESCRIPTIONS[name]
        if name == 'get_workbench' and not can_relay:
            description = ('按权限查看本人任务。execute 我执行，created 我创建，review 我验收。无卡片时按任务号、'
                           '标题、状态、截止日和下一步用文字回答。 '
                           'View my tasks. Without cards, summarize task number, title, status, due date and next step.')
        if name == 'create_task_intent' and not can_relay:
            # Keep discovery consistent with execution. Never mutate shared tool schemas.
            schema = deepcopy(schema)
            schema['properties']['action']['enum'].remove('authorize_relay')
            schema['properties'].pop('workspace', None)
            description = ('生成十分钟有效的本人确认链接。仅按任务提供的动作请求，交接使用 resume_here 和 handoff，'
                           '验收或退回需核对最新交付。此连接不支持自动接力。 '
                           'Create a confirmation link for an available task action. '
                           'Manual handoffs require resume_here and handoff. No automatic handoff.')
            if 'workbench:execute' not in scopes:
                actions = schema['properties']['action']['enum']
                actions.remove('start_here')
                actions.remove('resume_here')
                schema['properties'].pop('handoff', None)
                description = ('生成十分钟有效的本人确认链接。验收或退回需核对最新交付。当前连接无法直接执行任务。 '
                               'Create a confirmation link. Check the latest delivery before accepting or returning it. '
                               'This connection cannot run tasks.')
        if 'workbench:execute' in scopes and name == 'renew_claim':
            schema = deepcopy(schema)
            schema['properties']['lease_seconds']['maximum'] = 900
        app_tool = 'get_workbench' if 'workbench:read' in scopes else 'list_my_tasks'
        meta = {'ui': {'resourceUri': _resource_uri(scopes)}} if name == app_tool else None
        if name == 'platform_catalog':
            meta = {'ui': {'resourceUri': PLATFORM_URI}}
        if name == 'get_workbench' and 'workbench:execute' in scopes:
            meta['devflow/workbenchMode'] = 'interactive'
        tools.append(types.Tool(
            name=name, description=description, inputSchema=schema, _meta=meta,
            annotations=types.ToolAnnotations(readOnlyHint=name not in WRITE_TOOLS, destructiveHint=name=='platform_execute',
                                              idempotentHint=True, openWorldHint=name=='platform_execute')))
    return types.ListToolsResult(tools=tools)


async def _call_tool(ctx, params):
    token = bearer(ctx.request.headers) if ctx.request else ''
    try:
        args = params.arguments or {}
        result = await anyio.to_thread.run_sync(lambda: dispatch(token, params.name, args))
        if params.name == 'get_codex_relay':
            # 每次读取重新认证，等待期间不占用 SQLite 连接或写锁。
            end = time.monotonic() + args.get('wait_seconds',0)
            while result['data']['state'] == 'pending' and time.monotonic() < end:
                await anyio.sleep(min(2,max(0,end-time.monotonic())))
                result = await anyio.to_thread.run_sync(lambda: dispatch(token, params.name, args))
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result)
    except AppError as error:
        result = {'ok': False, 'code': error.code, 'message': str(getattr(error, 'message', error)), 'request_id': (params.arguments or {}).get('request_id'), 'retryable': error.code in ('STORAGE_BUSY', 'RATE_LIMITED'), 'details': getattr(error, 'details', None)}
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result, isError=True)
    except Exception:
        # Keep transport diagnostics independent of user-controlled idempotency keys.
        incident_id = uuid4().hex
        logger.exception('MCP tool failure: %s request_id=%s', params.name, incident_id)
        result = {'ok': False, 'code': 'INTERNAL_ERROR', 'message': f'服务处理失败，请凭 request_id 查询日志：{incident_id}', 'request_id': (params.arguments or {}).get('request_id') or incident_id, 'incident_id': incident_id, 'retryable': False}
        return types.CallToolResult(content=[types.TextContent(type='text', text=json.dumps(result, ensure_ascii=False))], structuredContent=result, isError=True)


def get_mcp_server():
    load_extensions()
    instructions = (
        '仅执行本人明确委托的操作。更新前读取 version，写入传唯一 request_id。'
        '有 platform_catalog 时可按页面路径、模块或关键词查本人可用操作，再按 action 查参数并用 platform_query 或 platform_execute。'
        '待确认仅返回原链接，绝不索要密码、凭证或验证码，用 platform_receipt 核对结果。'
        '本人明确要求发布给自己做且自己验收时使用 tasks.add_todo。委托整理、建议或建草稿时不使用此操作。'
        '本人领取、开始、送验自己的成果或补录独立已完成工作，按目录使用 tasks.claim、tasks.claim_start、tasks.submit_own 或 tasks.record_completed，缺权限时引导至 /mine。不要授权 AI 或派给订阅。'
        '仅明确委托 AI 执行时先核对 get_workbench 的 dispatch_device_ids 和 list_devices，优先用 request_run 交给本人在线订阅。'
        '排队后由订阅扫描并启动项目会话，勿重复领取。仅明确在当前对话处理时才用 claim_task_direct。'
        '已授权 AI 执行并完成的成果按委托用 submit_results_batch 批量送验，不再逐项确认。'
        'AI 单项用 submit_result 送验。普通新建任务仅产生草稿。已委托的验收和 AI 执行确认优先使用 apply_task_decision。'
        '已委托直接发布和编辑时，按本人明确指令先用 get_task 核对版本与 allowed_actions，再用 publish_task 或 edit_task。'
        '普通任务凭证的管理操作需要 tasks:manage，范围限本人已有权限。自动订阅不发布或验收，不自行改派、合并或部署。')
    return Server('研发任务中心', version='1.0.0', instructions=instructions, on_list_resources=_list_resources,
                  on_read_resource=_read_resource, on_list_tools=_list_tools, on_call_tool=_call_tool,
                  get_tool_input_schema=TOOL_SCHEMAS.get)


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
        self._transport = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=origins)
        self.session_manager = StreamableHTTPSessionManager(self.mcp_server, stateless=True, json_response=True, security_settings=self._transport, max_request_body_size=1048576)
        self._requests = defaultdict(deque)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return
        request = Request(scope, receive)
        token = bearer(request.headers)
        try:
            check_transport(request, token)
            def check():
                with database.SessionLocal() as db:
                    credential, _ = authenticate(db, token, mcp=True)
                    return credential.id.startswith("opc-") and tool_visible("put_opc_output",credential)
            personal_upload = await anyio.to_thread.run_sync(check)
        except AppError as error:
            await JSONResponse({'code': error.code, 'message': str(getattr(error, 'message', error))}, status_code=401, headers={'WWW-Authenticate': challenge()})(scope, receive, send)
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
        # 原团队传输仍为 1 MiB。仅已认证的个人执行端按需接收 3 MiB 文件的 Base64 和请求元数据。
        if personal_upload and request.method == "POST":
            length = request.headers.get("content-length","")
            if not length.isdecimal() or len(length)>8 or int(length)>1048576:
                uploads = StreamableHTTPSessionManager(self.mcp_server, stateless=True, json_response=True,
                    security_settings=self._transport, max_request_body_size=4*1024*1024+65536)
                async with uploads.run():
                    await uploads.handle_request(scope,receive,send)
                return
        await self.session_manager.handle_request(scope, receive, send)


def create_mcp_app():
    return AuthenticatedMCPApp()
