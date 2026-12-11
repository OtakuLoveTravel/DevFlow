"""Official MCP SDK transport, using only the scoped Agent credential."""
import json
from contextlib import asynccontextmanager, AsyncExitStack
from urllib.parse import urlsplit

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client


class PlatformError(Exception):
    def __init__(self, code, retryable=False):
        self.code, self.retryable = code, retryable
        super().__init__(code)


class MCPClient:
    def __init__(self, session, http=None, url=None):
        self.session, self.http, self.url = session, http, url

    async def put(self, path, content):
        if not path.startswith('/api/v1/agent/uploads/') or urlsplit(path).netloc or '..' in path:
            raise PlatformError('UPLOAD_URL_REJECTED')
        origin = urlsplit(self.url)
        response = await self.http.put(f'{origin.scheme}://{origin.netloc}{path}', content=content)
        if response.status_code >= 400:
            raise PlatformError('UPLOAD_HTTP_ERROR', response.status_code >= 500)

    async def call(self, name, arguments):
        result = await self.session.call_tool(name, arguments)
        data = result.structured_content
        if data is None:
            data = json.loads(next(c.text for c in result.content if c.type == 'text'))
        if result.is_error or not data.get('ok'):
            raise PlatformError(data.get('code', 'MCP_ERROR'), data.get('retryable', False))
        return data['data']


@asynccontextmanager
async def connect(url, token, *, http_client=None):
    async with AsyncExitStack() as stack:
        http = http_client or await stack.enter_async_context(httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + token}, timeout=30, follow_redirects=False))
        async with streamable_http_client(url.rstrip('/') + '/', http_client=http) as streams:
            async with ClientSession(*streams, read_timeout_seconds=40) as session:
                await session.initialize()
                yield MCPClient(session, http, url)
