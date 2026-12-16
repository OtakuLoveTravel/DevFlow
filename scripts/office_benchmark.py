"""Isolated office benchmark. Run after building frontend/dist. No production DB or credentials."""
import argparse
import asyncio
from datetime import UTC, datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend/src'))


TOKENS = [secrets.token_hex(32) for _ in range(30)]


def setup():
    from task_center.core.database import init_db, SessionLocal
    from task_center.core.security import session_cookie
    from task_center.entrypoints.mcp.service import token_digest
    from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
    from task_center.models import User, Project, Team, ProjectTeam, ProjectMember, TeamMember, Task, WebSession, now

    init_db()
    expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    cookies = []
    with SessionLocal() as db:
        for i in range(10):
            db.add(User(id=f'u{i}', name=f'员工{i}', email=f'u{i}@example.invalid', password_hash='disabled',
                        role='manager' if i < 5 else 'member'))
        db.flush()
        db.add_all([Project(id='p', name='隔离性能样本'), Team(id='g', name='演示团队', manager_id='u0')])
        db.flush()
        db.add(ProjectTeam(project_id='p', team_id='g'))
        for i in range(10):
            uid = f'u{i}'
            role = 'manager' if i < 5 else 'member'
            db.add_all([ProjectMember(user_id=uid, project_id='p', role=role),
                        TeamMember(user_id=uid, team_id='g', role=role)])
            if i < 5:
                token = secrets.token_hex(32)
                cookies.append(dict(name=session_cookie(), value=token))
                db.add(WebSession(user_id=uid, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                  csrf=secrets.token_hex(32), expires_at=expires))
        for i in range(30):
            uid = f'u{i//3}'
            db.add(Task(id=f't{i}', number=f'LOAD-{i:02}', title=f'合成任务 {i}', project_id='p',
                        owner_team_id='g', assignee_id=uid, created_by='u0', status='in_progress',
                        ai_confirmations={uid:dict(at=now(), instructions='合成执行')}))
            db.add(AgentCredential(id=f'key{i}', user_id=uid, created_by=uid, name='合成凭证',
                                   token_hash=token_digest(TOKENS[i]), project_ids=['p'],
                                   scopes=['tasks:read','tasks:claim','tasks:write','results:submit']))
        db.flush()
        for i in range(30):
            db.add(TaskLease(id=f'l{i}', task_id=f't{i}', credential_id=f'key{i}', assignee_id=f'u{i//3}',
                             expires_at=expires))
        db.commit()
    return cookies


def pulse(n):
    from task_center.entrypoints.mcp.service import dispatch
    from task_center.models import now

    accepted = {}
    for i,token in enumerate(TOKENS):
        marker = f'批次{n}任务{i}已上报'
        ident = hashlib.sha256(f'l{i}'.encode()).hexdigest()[:24]
        result = dispatch(token, 'report_step_event', dict(task_id=f't{i}', run_id=f't{i}', lease_id=f'l{i}',
            expected_version=1, attempt_id=ident, session_alias='session-' + ident[:12], request_id=f'{n}-{i}',
            step_id='test', kind='running', summary=marker, occurred_at=now()))['data']
        accepted[marker] = datetime.fromisoformat(result['received_at']).timestamp() * 1000
    return accepted


def snapshot(expected='running'):
    from task_center.core.database import SessionLocal
    from task_center.core.security import principal_for_user
    from task_center.models import User
    from task_center.team_flow import build_team_flow

    with SessionLocal() as db:
        actor = principal_for_user(db.get(User, 'u0'))
        start = perf_counter()
        data = build_team_flow(db, actor)
        elapsed = (perf_counter() - start) * 1000
        sessions = [s for node in data['nodes'] for s in node['sessions']]
        assert len(data['desks']) == 10 and len(sessions) == 30
        assert all(s['current'] and s['state'] == expected for s in sessions)
        return elapsed


def metrics(samples):
    values = sorted(samples)
    return dict(n=len(values), **{f'p{p}_ms':round(values[math.ceil(len(values)*p/100)-1], 2) for p in (50,95,100)})


async def measure(args, app, cookies, folder):
    import uvicorn
    from playwright.async_api import async_playwright

    async def page_for(index, cookie):
        context = await browser.new_context(locale='zh-CN', viewport={'width':1440,'height':1000})
        await context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url+'/') else route.abort())
        await context.add_cookies([dict(cookie, url=url)])
        page = await context.new_page()
        page.set_default_timeout(15000)
        await page.goto(url + '/office')
        stations = page.locator('.floor.map button.station')
        await stations.nth(9).wait_for()
        if await stations.count() != 10:
            raise RuntimeError('Expected ten desks in the default floor plan')
        if args.view == 'scene':
            await page.get_by_role('button', name='查看动画与回放', exact=True).click()
            seats = page.locator('button.of-seat')
            await seats.nth(9).wait_for()
            if await seats.count() != 10:
                raise RuntimeError('Expected ten animated desks')
            seat = page.locator(f'button.of-seat[data-id="u{index}"]')
        else:
            seat = stations.filter(has=page.get_by_text(f'员工{index}', exact=True))
        await seat.click()
        drawer = page.get_by_role('dialog', name=f'员工{index}', exact=True)
        await drawer.get_by_role('button', name='会话与尝试', exact=True).click()
        await drawer.locator('.activity select').select_option(f't{index*3}')
        summary = drawer.locator('.activity article p').first
        await summary.wait_for()
        await summary.scroll_into_view_if_needed()
        if await page.evaluate('document.hidden'):
            raise RuntimeError('Foreground browser context required')
        return page

    async def observe(page, index, n, expiry=False):
        # Check the selected task and painted text in the open drawer. Never refresh the page here.
        return await page.evaluate("""([marker,expiry]) => new Promise((resolve,reject)=>{
          const deadline=Date.now()+(expiry?110000:15000)
          function shown(element){
            if(!element||document.hidden||!element.checkVisibility({opacityProperty:true,visibilityProperty:true}))return false
            const box=element.getBoundingClientRect()
            return box.width>0&&box.height>0&&element.contains(document.elementFromPoint(box.x+box.width/2,box.y+box.height/2))
          }
          function visible(){
            const article=document.querySelector('.el-drawer .activity article')
            const summary=article?.querySelector('p')
            const status=article?.querySelector('.session span')
            return shown(summary)&&summary.innerText.trim()===marker&&shown(status)&&
              status.innerText.includes(expiry?'信号未知':'运行中')
          }
          function read(){
            if(Date.now()>deadline)reject(new Error('Missing visible event: '+marker))
            else if(visible())requestAnimationFrame(()=>visible()?resolve([marker,Date.now()]):read())
            else requestAnimationFrame(read)
          }
          requestAnimationFrame(read)
        })""", [f'批次{n}任务{index*3}已上报',expiry])

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        url = f'http://127.0.0.1:{sock.getsockname()[1]}'
        config = uvicorn.Config(app, lifespan='off', log_level='warning')
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError('Server failed')
                await asyncio.sleep(.02)
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True, executable_path=args.chrome,
                    args=['--disable-background-networking','--disable-extensions'])
                pages = await asyncio.gather(*(page_for(i,cookie) for i,cookie in enumerate(cookies)))
                await asyncio.gather(*(observe(page,i,0) for i,page in enumerate(pages)))
                print('five visible session summaries:',args.view, flush=True)
                samples, intervals, periods = [], [], []
                last = None
                begin = perf_counter()
                for n in range(1,args.rounds+1):
                    await asyncio.sleep(max(0, begin+(n-1)*args.interval-perf_counter()))
                    accepted = await asyncio.to_thread(pulse, n)
                    if last:
                        intervals.extend(new-old for new,old in zip(accepted.values(),last.values(), strict=True))
                    last = accepted
                    results = await asyncio.gather(*(observe(page,i,n) for i,page in enumerate(pages)))
                    assert len({marker for marker,_ in results}) == 5
                    samples.extend(at-accepted[marker] for marker,at in results)
                    periods.append(await asyncio.to_thread(snapshot))
                    print('round', n, [round(x) for x in samples[-5:]], flush=True)
                report = dict(view=args.view, browser=browser.version, rounds=args.rounds, members=10, sessions=30, managers=5,
                              end_to_end=metrics(samples), direct_snapshot=metrics(periods), source=metrics(intervals),
                              observations=samples)
                if args.expiry:
                    results = await asyncio.gather(*(observe(page,i,args.rounds,True) for i,page in enumerate(pages)))
                    report['expiry'] = metrics([at-last[marker] for marker,at in results])
                    await asyncio.to_thread(snapshot,'unknown')
                (folder/'report.json').write_text(json.dumps(report, indent=2))
                print({k:v for k,v in report.items() if k!='observations'})
                await browser.close()
        finally:
            server.should_exit = True
            await task


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--view',choices=['floor','scene'],default='scene',help='Default floor plan or animated desks')
    parser.add_argument('--rounds',type=int,default=6)
    parser.add_argument('--interval',type=float,default=6)
    parser.add_argument('--chrome',help='Chrome executable, otherwise Playwright Chromium')
    parser.add_argument('--snapshot-only',action='store_true')
    parser.add_argument('--expiry',action='store_true',help='Stop reports and time the real unknown transition')
    args = parser.parse_args()
    if not 2 <= args.rounds <= 60 or not 5 <= args.interval <= 35:
        parser.error('Use 2–60 rounds and 5–35 second interval')
    base = ROOT/'.agent-tmp/office-dev/load'
    base.mkdir(exist_ok=True,parents=True)
    folder = Path(tempfile.mkdtemp(dir=base))
    print(folder, flush=True)
    for key in list(os.environ):
        if key.startswith('TASK_CENTER_'):
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED='1', TASK_CENTER_DATA_DIR=str(folder), TASK_CENTER_DISABLE_SCHEDULER='1')
    from task_center.main import app
    from task_center.core.database import engine
    if Path(engine.url.database).resolve().parent != folder/'db':
        raise RuntimeError('Refusing non-isolated storage')
    cookies = setup()
    pulse(0)
    print('warm-up snapshot ms', round(snapshot(),2), flush=True)
    if args.snapshot_only:
        print(metrics([snapshot() for _ in range(args.rounds)]))
    else:
        asyncio.run(measure(args, app, cookies, folder))


if __name__ == '__main__':
    main()
