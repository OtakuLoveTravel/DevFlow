import asyncio
import pytest

@pytest.mark.asyncio
async def test_reports_queue_but_health_requests_do_not_wait():
    from task_center.request_limits import ReportConcurrencyMiddleware
    active=0;peak=0;entered=asyncio.Event();release=asyncio.Event();health=asyncio.Event()
    async def app(scope,receive,send):
        nonlocal active,peak
        if scope['path'].startswith('/api/v1/reports/'):
            active+=1;peak=max(peak,active);entered.set()
            try:await release.wait()
            finally:active-=1
        else:health.set()
    middleware=ReportConcurrencyMiddleware(app)
    report={'type':'http','path':'/api/v1/reports/summary'}
    first=asyncio.create_task(middleware(report,None,None));await entered.wait()
    second=asyncio.create_task(middleware(report,None,None))
    await middleware({'type':'http','path':'/health/ready'},None,None)
    assert health.is_set() and peak==1
    release.set();await asyncio.gather(first,second);assert peak==1

@pytest.mark.asyncio
async def test_cancelled_report_releases_capacity():
    from task_center.request_limits import ReportConcurrencyMiddleware
    entered=asyncio.Event();release=asyncio.Event()
    async def app(scope,receive,send):entered.set();await release.wait()
    middleware=ReportConcurrencyMiddleware(app);scope={'type':'http','path':'/api/v1/reports/weekly'}
    first=asyncio.create_task(middleware(scope,None,None));await entered.wait();first.cancel()
    with pytest.raises(asyncio.CancelledError):await first
    release.set();await asyncio.wait_for(middleware(scope,None,None),1)
