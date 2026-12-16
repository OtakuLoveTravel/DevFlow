"""Opt-in, local-only real stdio -> HTTP tests. No real credentials or host profiles."""
import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import signal
import shutil
import socket
import subprocess
import threading
import time
import zipfile

from fastapi import FastAPI
from fastapi.responses import JSONResponse
import httpx
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
import pytest
import uvicorn

from task_center import agent_subscription, api, devices, plugin_pairing, files, workbench
from task_center.core import database
from task_center.entrypoints.mcp.api import router as artifact_router
from task_center.agent_plugins import CLIENTS
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.server import create_mcp_app
from test_mcp import mcp_db, published_task
from test_plugin_pairing import login


NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(
    os.getenv('DEVFLOW_PLUGIN_E2E') != '1' or not NODE,
    reason='set DEVFLOW_PLUGIN_E2E=1 on a test host with Node 18+ and loopback binding')


@pytest.fixture
def live(mcp_db,tmp_path,monkeypatch):
    for folder in ('tmp','files'):
        (tmp_path/folder).mkdir()
    for module in (database,files):
        monkeypatch.setattr(module,'DATA_DIR',tmp_path)
    task = published_task(mcp_db,title='隔离演示任务')
    for bucket in (plugin_pairing._grants,plugin_pairing._starts,plugin_pairing._polls):
        bucket.clear()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        base = 'http://127.0.0.1:'+str(sock.getsockname()[1])
        monkeypatch.setenv('TASK_CENTER_PUBLIC_URL',base)
        monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE',str(tmp_path/'signing.key'))
        monkeypatch.setenv('TASK_CENTER_SESSION_COOKIE','devflow_e2e')
        service = create_mcp_app()
        @asynccontextmanager
        async def lifespan(app):
            async with service.session_manager.run():
                yield
        app = FastAPI(lifespan=lifespan)
        for router in (artifact_router,workbench.router,api.router,devices.router,plugin_pairing.router,agent_subscription.router):
            app.include_router(router)
        app.mount('/mcp',service)
        @app.exception_handler(AppError)
        async def app_error(request,error):
            return JSONResponse({'code':error.code},status_code=error.status)
        server = uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False))
        thread = threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.03)
            assert server.started
            with httpx.Client(base_url=base,timeout=8,trust_env=False) as browser:
                browser.headers.update(login(browser))
                releases = browser.get('/agent-subscription/v2/manifest.json').raise_for_status().json()['plugins']
                yield browser,base,{r['name']:r for r in releases},task
        finally:
            server.should_exit=True
            thread.join(timeout=5)
            for bucket in (plugin_pairing._grants,plugin_pairing._starts,plugin_pairing._polls):
                bucket.clear()
            assert not thread.is_alive()


@pytest.fixture
def isolated(tmp_path):
    home = tmp_path/'sandbox'
    home.mkdir()
    (home/'.codex').mkdir()
    env = {key:os.environ[key] for key in ('PATH','SYSTEMROOT','SystemRoot','TEMP','TMP') if key in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),CODEX_HOME=str(home/'.codex'),
               DEVFLOW_NO_BROWSER='1',NO_PROXY='127.0.0.1')
    return home,env


def grant(browser,base,client,prompt,decision):
    assert 'tc_agent_' not in prompt and 'device_code' not in prompt
    ident = re.search(re.escape(base)+r'/automation\?device=([a-zA-Z0-9_-]+)',prompt)[1]
    code = re.search(r'\b[A-Z2-9]{4}-[A-Z2-9]{4}\b',prompt)[0]
    path = '/api/v1/plugin-pairing/'+ident
    record = browser.get(path).raise_for_status().json()
    assert record['client']==client and record['user_code']==code and record['status']=='pending'
    args = {'project_ids':['p1'],'can_create':True,'can_dispatch':client!='cursor','trust_http':False,'can_work':client=='codex'}
    browser.post(path+'/'+decision,json=args if decision=='approve' else {}).raise_for_status()
    return ident


async def online(browser,client):
    async with asyncio.timeout(7):
        while True:
            rows = browser.get('/api/v1/devices').raise_for_status().json()['devices']
            for row in rows:
                if row['client']==client and not row['revoked'] and row['online']:
                    assert not row['enabled'] and row['capabilities']==['workbench']
                    return row['id']
            await asyncio.sleep(.1)


async def upload_fixture(session,browser,task,home):
    async def call(name,**kwargs):
        result = await session.call_tool(name,kwargs)
        assert result.structured_content['ok'], result.structured_content
        return result.structured_content['data']
    task_id = task['id']
    assert not (await call('get_task',task_id=task_id))['execution_lease']
    intent = await call('create_task_intent',task_id=task_id,request_id='manual-start',
                        expected_version=task['version'],action='start_here')
    browser.post('/api/v1/workbench/intents/'+intent['id']+'/confirm',json={}).raise_for_status()
    task_detail = await call('get_task',task_id=task_id)
    lease = task_detail['execution_lease']
    assert task_detail['quality_checklist']
    data = b'[insert title here]\n' + b'test '*20000
    first,second = data[:98304],data[98304:]
    args = dict(task_id=task_id,lease_id=lease['lease_id'],request_id='fixture-upload',
                filename='evidence.txt',content_type='text/plain',size=len(data))
    for offset,part,final in ((0,first,False),(len(first),second,True)):
        chunk = dict(args,offset=offset,final=final,data_base64=base64.b64encode(part).decode())
        reply = await call('upload_output',**chunk)
        assert reply == await call('upload_output',**chunk)
        if not final:
            assert reply=={'received':len(first)}
    assert reply['ready']
    item, = (await call('get_task',task_id=task_id))['files']
    assert item['id']==reply['file_id']
    check = await call('review_delivery',task_id=task_id,lease_id=lease['lease_id'],
                       expected_version=task_detail['version'],file_ids=[item['id']],summary='附件核对')
    assert len(check['quality_warnings'])==1 and '第1行' in check['quality_warnings'][0]
    assert 'insert title' not in str(check)
    stored, = (home.parent/'files').iterdir()
    assert stored.read_bytes()==data
    # Exercise the signed stdio package through the browser confirmation boundary.
    from test_handoff import evidence
    info = dict(task_id=task_id,expected_version=task_detail['version'])
    original = dict(**info,lease_id=lease['lease_id'])
    frozen = await call('save_handoff',**original,evidence=evidence(),request_id='relay-freeze')
    proof = dict(handoff_id=frozen['handoff_id'],commit=evidence()['commit'],clean=True)
    await call('confirm_handoff_stop',**original,**proof,stopped=True,pushed=True,request_id='relay-stop')
    handoff = await call('get_handoff',task_id=task_id)
    assert handoff['snapshot']['state']=='ready'
    ticket = await call('create_task_intent',**info,request_id='relay-resume',action='resume_here',
                        handoff=dict(**proof,workspace_project_id='p1'))
    browser.post('/api/v1/workbench/intents/'+ticket['id']+'/confirm',json={}).raise_for_status()
    resumed = await call('get_task',task_id=task_id)
    renewed = resumed['execution_lease']['lease_id']
    assert renewed != lease['lease_id']
    sent = await call('submit_result',**info,request_id='relay-submit',lease_id=renewed,
                      summary='接力执行核对附件',test_evidence='合成附件回读一致',file_ids=[item['id']],
                      delivery_review='已核对附件内容，保留示例中的模板提示',quality_warnings=check['quality_warnings'])
    assert sent['status']=='pending_review'


@pytest.mark.asyncio
@pytest.mark.parametrize('name',CLIENTS)
@pytest.mark.parametrize('protocol',['2025-11-25','2026-07-28'])
async def test_packaged_bridge_grant_and_reconnect(live,isolated,name,protocol):
    browser,base,releases,task = live
    home,env = isolated
    client = CLIENTS[name]
    release = releases[name]
    assert release['url'].startswith(base+'/')
    bundle = browser.get(release['url']).raise_for_status().content
    assert hashlib.sha256(bundle).hexdigest()==release['sha256']
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        archive.extractall(home)
    bridge, = home.rglob('bridge.cjs')
    params = StdioServerParameters(command=NODE,args=[str(bridge)],env=env,cwd=home)
    events = asyncio.Queue()
    async def receive(message):
        method = getattr(getattr(message,'root',message),'method',None)
        if method:
            await events.put(method)
    async def changed():
        async with asyncio.timeout(9):
            methods = set()
            while len(methods)<2:
                methods.add(await events.get())
            assert methods == {'notifications/tools/list_changed','notifications/resources/list_changed'}
    with (home/'bridge-log').open('w') as log:
        async with stdio_client(params,errlog=log) as streams, ClientSession(
                *streams,read_timeout_seconds=12,message_handler=receive) as session:
            await (session.initialize() if protocol=='2025-11-25' else session.discover())
            assert session.protocol_version==protocol
            assert [t.name for t in (await session.list_tools()).tools]==['connect_devflow']
            assert not (await session.list_resources()).resources
            assert not (await session.list_resource_templates()).resource_templates
            async def connect(decision):
                answer = await session.call_tool('connect_devflow',{})
                return grant(browser,base,client,answer.content[0].text,decision)
            rejected = await connect('deny')
            async with asyncio.timeout(9):
                while any((home/'.devflow/plugins').glob('*.pending')):
                    await asyncio.sleep(.1)
            assert not list((home/'.devflow/plugins').glob('*.key'))
            first = await connect('approve')
            assert first!=rejected
            await changed()
            async def workbench():
                tools = {t.name:t for t in (await session.list_tools()).tools}
                assert {'get_workbench','list_devices','create_task','get_integration_capabilities'} <= tools.keys()
                assert not {'get_team_flow','capture_work','save_knowledge_draft'} & tools.keys()
                caps = (await session.call_tool('get_integration_capabilities', {})).structured_content['data']
                assert caps['version'] == 1 and not caps['events']
                assert 'get_workbench' in caps['tools'] and 'get_team_flow' not in caps['tools']
                assert ('request_run' in tools) == (client!='cursor')
                assert not {'device_heartbeat','claim_task','complete_task'} & tools.keys()
                if client=='codex':
                    assert tools['upload_output'].meta['ui']['visibility']==['app']
                else:
                    assert 'upload_output' not in tools
                uri = tools['get_workbench'].meta['ui']['resourceUri']
                assert [r.uri for r in (await session.list_resources()).resources] == [uri]
                html = (await session.read_resource(uri)).contents[0].text
                assert 'ui/initialize' in html and '__DEVFLOW_HOST__' not in html and 'tc_agent_' not in html
                result = await session.call_tool('get_workbench',{'view':'execute','limit':20})
                assert result.structured_content['data']['items'][0]['id']==task['id']
                detail = await session.call_tool('get_task',{'task_id':task['id']})
                assert detail.structured_content['data']['id']==task['id']
                return await online(browser,client)
            device = await workbench()
            if client=='cursor':
                draft = await session.call_tool('create_task', {'request_id':'cursor-draft','task':{
                    'title':'本地测试草稿','project_id':'p1','owner_team_id':'team1','type':'development'}})
                assert draft.structured_content['data']['status']=='draft'
            if client=='codex':
                await upload_fixture(session,browser,task,home)
            browser.post('/api/v1/devices/'+device+'/disconnect',json={}).raise_for_status()
            assert [t.name for t in (await session.list_tools()).tools]==['connect_devflow']
            denied = await session.call_tool('get_task',{'task_id':task['id']})
            assert denied.is_error and not denied.structured_content
            await changed()
            assert await connect('approve') != first
            await changed()
            assert await workbench() != device
    assert 'tc_agent_' not in (home/'bridge-log').read_text()


@pytest.mark.parametrize('name',['codex.zip','codebuddy-ide.zip','codebuddy.zip','cursor.zip'])
def test_real_one_command_installer_and_bad_hash(live,isolated,name):
    browser,base,releases,_ = live
    home,env = isolated
    if name=='codex.zip' and not shutil.which('codex'):
        pytest.skip('Codex CLI unavailable')
    real_buddy = name=='codebuddy.zip' and os.getenv('DEVFLOW_REAL_CODEBUDDY')=='1'
    if real_buddy:
        assert shutil.which('codebuddy'), '需要安装 CodeBuddy Code CLI'
        env.update(DISABLE_TELEMETRY='1',DISABLE_AUTOUPDATER='1',DO_NOT_TRACK='1',CI='1',NO_COLOR='1')
    elif name=='codebuddy.zip':
        if os.name=='nt':
            pytest.skip('POSIX simulated CodeBuddy CLI')
        directory = home/'bin'
        directory.mkdir()
        exe = directory/'codebuddy'
        exe.write_text('#!/bin/sh\necho "$@" >> "$HOME/host-calls"\n')
        exe.chmod(0o700)
        env['PATH'] = str(directory)+os.pathsep+env['PATH']
    release = releases[name]
    assert release['installer_url'].startswith(base+'/')
    entry,flag,expression = shlex.split(release['command'])
    assert (entry,flag)==('node','-e')
    assert release['installer_url'] in expression and release['installer_sha256'] in expression
    env['DEVFLOW_SIGNING_FINGERPRINT'] = release['signature']['fingerprint']
    tampered = expression.replace(release['installer_sha256'],'0'*64)
    probe = subprocess.run([NODE,'-e',tampered],env=env,cwd=home,capture_output=True,timeout=10)
    assert probe.returncode and b'checksum mismatch' in probe.stderr and not (home/'.devflow').exists()
    with (home/'setup.log').open('wb') as log:
        process = subprocess.Popen([NODE,'-e',expression],env=env,cwd=home,stdout=log,stderr=log,
                                   start_new_session=os.name=='posix')
        try:
            for _ in range(600 if real_buddy else 150):
                prompt = (home/'setup.log').read_text(encoding='utf-8',errors='replace')
                if '核对设备码' in prompt or process.poll() is not None:
                    break
                time.sleep(.1)
            grant(browser,base,release['client'],prompt,'approve')
            assert process.wait(timeout=12)==0
        finally:
            if process.poll() is None:
                if os.name=='posix':
                    os.killpg(process.pid,signal.SIGTERM)
                else:
                    process.terminate()
                process.wait(timeout=5)
    assert 'tc_agent_' not in (home/'setup.log').read_text(encoding='utf-8')
    assert len(list((home/'.devflow/plugins').glob('*.key')))==1
    saved, = (home/'.devflow/plugins').glob('*.key')
    previous = saved.stat().st_mtime_ns
    repeat = subprocess.run([NODE,'-e',expression],env=env,cwd=home,capture_output=True,timeout=60)
    assert repeat.returncode == 0 and saved.stat().st_mtime_ns == previous
    dest = home/'.devflow/marketplaces'/release['client']
    if name=='codex.zip':
        command = subprocess.run(['codex','mcp','list','--json'],env=env,cwd=home,capture_output=True,timeout=20)
        entry, = [r for r in json.loads(command.stdout) if r['name']=='devflow']
        assert entry['enabled'] and entry['transport']['type']=='stdio'
        transport=entry['transport']
        assert (Path(transport['cwd'])/transport['args'][0]).is_file()
    assert (dest/'plugins/devflow/bridge.cjs').is_file()
    if name=='codex.zip':
        assert 'devflow@devflow-local' in (home/'.codex/config.toml').read_text()
        assert list((home/'.codex/plugins/cache').rglob('bridge.cjs'))
    if name in ('codebuddy-ide.zip','cursor.zip'):
        directory = '.cursor' if name=='cursor.zip' else '.codebuddy'
        server = json.loads((home/directory/'mcp.json').read_bytes())['mcpServers']['devflow']
        assert server['args']==[str(dest/'plugins/devflow/bridge.cjs')]
    if real_buddy:
        installed = subprocess.run(['codebuddy','plugin','list'],env=env,cwd=home,capture_output=True,timeout=30)
        assert installed.returncode==0 and b'devflow' in installed.stdout
        assert any((home/'.codebuddy').rglob('bridge.cjs'))
    elif name=='codebuddy.zip':
        assert 'plugin install devflow@devflow-local' in (home/'host-calls').read_text()
