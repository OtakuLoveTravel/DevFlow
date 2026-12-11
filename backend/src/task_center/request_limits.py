"""在小内存实例中排队高开销报表，不占用健康检查或普通页面的并发额度。"""
import asyncio
from weakref import WeakKeyDictionary


class ReportConcurrencyMiddleware:
    def __init__(self, app, max_concurrent_reports=1):
        self.app=app
        self.max_concurrent_reports=max_concurrent_reports
        self._limits=WeakKeyDictionary()

    async def __call__(self, scope, receive, send):
        if scope['type']!='http' or not scope.get('path','').startswith('/api/v1/reports/'):
            return await self.app(scope,receive,send)
        loop=asyncio.get_running_loop()
        limiter=self._limits.get(loop)
        if limiter is None:
            limiter=asyncio.Semaphore(self.max_concurrent_reports)
            self._limits[loop]=limiter
        async with limiter:
            await self.app(scope,receive,send)
