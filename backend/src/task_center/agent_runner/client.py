"""Official MCP SDK transport, using only the scoped Agent credential."""
import json
import re
from contextlib import asynccontextmanager, AsyncExitStack
from urllib.parse import urlsplit, quote

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


class PlatformError(Exception):
    def __init__(self, code, retryable=False):
        self.code, self.retryable = code, retryable
        super().__init__(code)


def http_error(response):
    code={401:'UNAUTHENTICATED',403:'FORBIDDEN',428:'PASSWORD_CHANGE_REQUIRED',429:'RATE_LIMITED'}.get(response.status_code,'HTTP_'+str(response.status_code))
    try:
        candidate=response.json().get('code')
        if isinstance(candidate,str) and re.fullmatch('[A-Z][A-Z0-9_]{0,63}',candidate):code=candidate
    except (ValueError,AttributeError):pass
    return PlatformError(code,response.status_code==429 or response.status_code>=500)


def normalize_exception(error):
    if isinstance(error,BaseExceptionGroup):
        leaves=[normalize_exception(e) for e in error.exceptions]
        return next((e for e in leaves if isinstance(e,PlatformError)),leaves[0])
    if isinstance(error,httpx2.HTTPStatusError):return http_error(error.response)
    if isinstance(error,(httpx2.TimeoutException,TimeoutError)):return PlatformError('NETWORK_TIMEOUT',True)
    if isinstance(error,httpx2.RequestError):return PlatformError('NETWORK_ERROR',True)
    return error


class MCPClient:
    def __init__(self, session, http=None, url=None):
        self.session, self.http, self.url = session, http, url

    async def supports_devices(self):
        listed = await self.session.list_tools()
        self.tool_fields = {item.name:set((getattr(item,'input_schema',{}) or {}).get('properties',{}))
                            for item in listed.tools}
        return any(item.name == 'device_heartbeat' for item in listed.tools)

    async def put(self, path, content):
        if not path.startswith('/api/v1/agent/uploads/') or urlsplit(path).netloc or '..' in path:
            raise PlatformError('UPLOAD_URL_REJECTED')
        origin = urlsplit(self.url)
        response = await self.http.put(f'{origin.scheme}://{origin.netloc}{path}', content=content)
        if response.status_code >= 400:
            raise http_error(response)

    async def call(self, name, arguments):
        result = await self.session.call_tool(name, arguments)
        data = result.structured_content
        if data is None:
            data = json.loads(next(c.text for c in result.content if c.type == 'text'))
        if result.is_error or not data.get('ok'):
            raise PlatformError(data.get('code', 'MCP_ERROR'), data.get('retryable', False))
        return data['data']


@asynccontextmanager
async def connect(url, token, *, http_client=None, account_name=None, user_id=None, credential_id=None):
    try:
        async with AsyncExitStack() as stack:
            http = http_client or await stack.enter_async_context(httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + token}, timeout=30, follow_redirects=False))
            if account_name:
                origin=urlsplit(url)
                response=await http.get(f'{origin.scheme}://{origin.netloc}/api/v1/agent-subscription/profile',
                    headers={'Authorization':'Bearer '+token,'X-Agent-Account':quote(account_name,safe='')})
                if response.status_code!=200:raise http_error(response)
                profile = response.json()
                if (profile.get('account_name')!=account_name or user_id and profile.get('user_id')!=user_id
                        or credential_id and profile.get('credential_id')!=credential_id):
                    raise PlatformError('ACCOUNT_KEY_MISMATCH')
            async with streamable_http_client(url.rstrip('/') + '/', http_client=http) as streams:
                async with ClientSession(*streams, read_timeout_seconds=40) as session:
                    await session.initialize()
                    yield MCPClient(session, http, url)
    except Exception as error:
        converted=normalize_exception(error)
        if converted is error:raise
        raise converted from None
