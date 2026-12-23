"""Cross-host discovery, cached resources and localized pairing without real clients."""
import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest

from task_center.agent_plugins import CLIENTS, VERSION, plugin_bytes
from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
from test_mcp import mcp_db
from test_office_plugin_contract import session_for
from test_plugin_pairing import APPROVAL, client, login, poll, start


@pytest.mark.asyncio
@pytest.mark.parametrize('host,execute', [('claude', True), ('codebuddy', False),
                                          ('codebuddy-ide', True), ('cursor', False),
                                          ('codex', False), ('codex', True)])
async def test_discovery_matches_connection(client, mcp_db, host, execute):
    path, payload, _ = start(client, host)
    client.post(path + '/approve', headers=login(client), json=dict(APPROVAL, can_work=execute)).raise_for_status()
    async with session_for(poll(client, payload)['token']) as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        relay = host == 'codex' and execute
        result = await session.call_tool('get_integration_capabilities', {})
        assert not result.is_error
        capabilities = result.structured_content['data']
        assert capabilities['plugin_version'] == VERSION
        assert capabilities['feedback'] == capabilities['help']+'#feedback'
        assert set(capabilities['tools']) == set(tools)
        assert not {'capture_work','save_knowledge_draft','get_team_flow','get_project_risks',
                    'recommend_assignees','claim_task','receive_handoff'} & set(tools)
        intent = tools['create_task_intent']
        fields = intent.input_schema['properties']
        actions = fields['action']['enum']
        assert ('authorize_relay' in actions) == ('workspace' in fields) == relay
        assert ('authorize_relay' in intent.description) == relay
        assert ('start_here' in actions) == ('resume_here' in actions) == ('handoff' in fields) == execute
        assert ('claim_codex_relay' in tools) == relay
        assert ('get_codex_relay' in tools) == relay
        assert ('reserve_codex_successor' in tools) == relay
        assert 'authorize_relay' in TOOL_SCHEMAS['create_task_intent']['properties']['action']['enum']
        assert 'platform_catalog' not in tools
        assert all('/platform/' not in str(r.uri) for r in (await session.list_resources()).resources)
        uri = str(tools['get_workbench'].meta['ui']['resourceUri'])
        revision = '-r' + VERSION.replace('.', '')
        assert uri.endswith(revision)
        for suffix in ('', '-r211', '-r212', '-r213', '-r214', '-r215', '-r216', '-r217', '-r218', '-r219', '-r2110', '-r2111', '-r2112', revision):
            html = (await session.read_resource(uri.removesuffix(revision) + suffix)).contents[0].text
            assert "version:'" + VERSION + "'" in html
            config = json.loads(html.split('const config=', 1)[1].splitlines()[0])
            assert ('claim_codex_relay' in config['tools']) == relay
            assert set(config['tools']) == set(tools)


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
@pytest.mark.parametrize('archive,host', CLIENTS.items())
def test_unpaired_bilingual_discovery(tmp_path, monkeypatch, archive, host):
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', str(tmp_path/'signing.key'))
    with zipfile.ZipFile(io.BytesIO(plugin_bytes(archive, 'https://example.invalid'))) as package:
        package.extractall(tmp_path)
    bridge, = tmp_path.rglob('bridge.cjs')
    assert f"const version = '{VERSION}'" in bridge.read_text()
    if host != 'codex':
        assert 'Getting started' in (tmp_path/'README.md').read_text()
        assert 'Never claim automatically' in (bridge.parent/'instructions.md').read_text()
    mock = tmp_path/'offline.cjs'
    mock.write_text("globalThis.fetch=async()=>{throw Error('offline')}")
    for language, label in [('en_US.UTF-8', 'Verify the code'), ('zh_CN.UTF-8', '核对设备码')]:
        env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path),
                   LC_ALL=language, DEVFLOW_NO_BROWSER='1')
        result = subprocess.run(['node', '-r', str(mock), str(bridge)], cwd=tmp_path,
                                input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n', text=True,
                                capture_output=True, check=True, timeout=10, env=env)
        tool, = json.loads(result.stdout)['result']['tools']
        assert tool['name'] == 'connect_devflow'
        assert label in tool['description']


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
@pytest.mark.parametrize('language', ['en-US', 'zh-CN'])
def test_bundled_sidebar_discovery_and_recovery(tmp_path, language):
    from task_center.agent_plugins import workbench_vsix

    with zipfile.ZipFile(io.BytesIO(workbench_vsix('https://example.invalid'))) as package:
        package.extractall(tmp_path)
    folder = tmp_path/'extension'
    assert json.loads((folder/'package.json').read_text())['version'] == VERSION
    mock = folder/'node_modules/vscode'
    mock.mkdir(parents=True)
    (mock/'index.js').write_text('module.exports=globalThis.vscode')
    (folder/'check.cjs').write_text("""
const assert=require('node:assert/strict')
const language=process.argv[2]
let provider,refresh,recv,reply,key
const calls=[]
globalThis.vscode={
  env:{language},
  window:{registerWebviewViewProvider(name,p){provider=p}},
  commands:{registerCommand(name,run){refresh=run}}
}
require('./pairing.cjs').credential=()=>key
const read=['get_workbench','list_projects','get_today_plan','get_notifications','get_handoff',
  'get_execution_status','get_integration_capabilities','get_daily_report','extract_material']
const denied=['claim_codex_relay','get_codex_relay','reserve_codex_successor','claim_task','create_material_drafts']
globalThis.fetch=async(url,opts)=>{
  assert.equal(url,'https://example.invalid/mcp/')
  const {id,method,params}=JSON.parse(opts.body)
  const names=[...read,...denied,'create_task_intent']
  calls.push(params.name||method)
  return {ok:true,json:async()=>({id,jsonrpc:'2.0',result:method==='tools/list'
    ?{tools:names.map(name=>({name}))}:{structuredContent:{ok:true,data:{items:[]}}}})}
}
const web={onDidReceiveMessage(fn){recv=fn;return {dispose(){}}},postMessage(msg){reply=msg}}
const call=(name,args={})=>recv({id:4,jsonrpc:'2.0',method:'tools/call',params:{name,arguments:args}})
;(async()=>{
  require('./sidecar.cjs').activate({subscriptions:[],extension:{packageJSON:require('./package.json')}})
  await provider.resolveWebviewView({webview:web,onDidDispose(){}})
  assert(web.html.includes(language==='en-US'?'Workbench unavailable':'工作台尚未连接'))
  assert(web.html.includes('connect_devflow'))
  assert(!web.html.includes('<script'))
  key='temporary-test-value'
  await refresh()
  assert(!web.html.includes(key))
  const config=JSON.parse(web.html.match(/const config=(.+)/)[1])
  assert(config.sidebarTools&&config.locale===language)
  assert.deepEqual(config.tools,[...read,'create_task_intent'])
  assert(!config.create&&!config.dispatch&&!config.work)
  for(const name of read){await call(name);assert(reply.result.structuredContent.ok)}
  for(const name of [...denied,'create_task_intent']){
    await call(name,{action:'authorize_relay'})
    assert.equal(reply.error.code,-32601)
    assert.equal(reply.error.message,language==='en-US'?'This operation is unavailable.':'此操作未开放。')
  }
  assert.deepEqual(calls,['tools/list',...read])
})().catch(e=>{console.error(e);process.exitCode=1})
""")
    subprocess.run(['node', 'check.cjs', language], cwd=folder, check=True, timeout=10,
                   env=dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path)))


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_integration_panel_respects_both_client_and_service(tmp_path):
    from pathlib import Path
    source = (Path(__file__).parents[1]/'src/task_center/entrypoints/mcp/workbench-v2.html').read_text()
    function = source[source.index('function drawConnection('):source.index('async function showPanel(')]
    script = """
const assert=require('node:assert/strict')
const config={base:'https://example.invalid',tools:['get_workbench','get_integration_capabilities']}
let english=false
const ui=(zh,en)=>english?en:zh
const node=(type,text)=>({type,text,children:[],append(...items){this.children.push(...items)}})
const link=(text,href)=>({text,href})
""" + function + """
const read=data=>{
  const out=node('main')
  drawConnection(out,data)
  return JSON.stringify(out)
}
const old=read({version:1,tools:config.tools})
assert(old.includes('未开通建草稿')&&old.includes('管理连接')&&!old.includes('查看帮助'))
const data={connection:{client:'codex',reported_version:'2.1.3'},version:1,plugin_version:'2.1.4',
  help:'/api/v1/integrations/help',feedback:'/api/v1/integrations/help#feedback',
  tools:[...config.tools,'device_heartbeat','request_run','list_devices','get_task','create_task_intent',
    'submit_result','review_delivery','claim_codex_relay','list_projects','get_task_form_options','create_task']}
const restricted=read(data)
assert(!restricted.includes('claim_codex_relay')&&!restricted.includes('device_heartbeat'))
assert(restricted.includes('最近上报版本 v2.1.3')&&restricted.includes('可安装版本 v2.1.4'))
assert(restricted.includes('接口 v1')&&restricted.includes('单独订阅'))
assert(restricted.includes('/help?lang=zh-CN#feedback'))
Object.assign(config,{tools:data.tools,projects:true,work:true,dispatch:true,create:true})
const interactive=read(data)
assert(interactive.includes('可建草稿')&&interactive.includes('可派给本人设备'))
assert(interactive.includes('可申请 Codex 单任务接力')&&interactive.includes('本人确认后'))
assert(!interactive.includes('device_heartbeat'))
data.tools.push('claim_task_direct','submit_results_batch')
assert(read(data).includes('直接领取和批量送验')&&!read(data).includes('本人确认后'))
assert(!read({...data,connection:{paused:true}}).includes('直接领取和批量送验'))
english=true
assert(read(data).includes('/help?lang=en-US#feedback'))
const partial=read({...data,tools:['get_workbench','submit_result','claim_codex_relay'],connection:null,
                    help:'https://wrong.invalid',feedback:'//wrong.invalid'})
assert(!partial.includes('wrong.invalid')&&!partial.includes('Request a Codex handoff'))
assert(partial.includes('Draft creation unavailable')&&partial.includes('cannot run them in chat'))
assert(!partial.includes('Last reported'))
"""
    subprocess.run(['node', '-'], input=script, text=True, check=True, cwd=tmp_path, timeout=10)

@pytest.mark.asyncio
@pytest.mark.parametrize('host', sorted(CLIENTS.values()))
async def test_account_only_mcp_tools_use_current_account(client, mcp_db, host):
    path, payload, _ = start(client, host)
    client.post(path + '/approve', headers=login(client), json=dict(
        project_ids=[], all_projects=True, can_create=False, can_work=False, can_platform=True,
        trust_http=False)).raise_for_status()
    async with session_for(poll(client, payload)['token']) as session:
        tools = {tool.name:tool for tool in (await session.list_tools()).tools}
        assert set(tools) == {'platform_catalog','platform_query','platform_execute','platform_receipt'}
        assert tools['platform_execute'].annotations.destructive_hint
        uri = tools['platform_catalog'].meta['ui']['resourceUri']
        assert str(uri).endswith('-r' + VERSION.replace('.', ''))
        assert [str(r.uri) for r in (await session.list_resources()).resources] == [uri]
        html = (await session.read_resource(uri)).contents[0].text
        assert (await session.read_resource('ui://devflow/platform/v1')).contents[0].text == html
        assert 'platform_catalog' in html and 'platform_execute' not in html
        assert 'tasks.list' in html and '__DEVFLOW_HOST__' not in html
        assert 'local-test-only' not in html
        result = await session.call_tool('platform_catalog', {'module':'leave'})
        assert not result.is_error
        assert result.structured_content['data']['account']['id']=='alice'
        create = await session.call_tool('platform_execute', dict(action='leave.create',request_id='trip',
            body=dict(user_id='alice',kind='vacation',start_date='2027-01-05',end_date='2027-01-06')))
        assert not create.is_error
        periods = await session.call_tool('platform_query', dict(action='leave.list'))
        assert periods.structured_content['data'][0]['user_id']=='alice'
        receipt = await session.call_tool('platform_receipt', dict(request_id='trip'))
        assert receipt.structured_content['data']['status']=='done'
        denied = await session.call_tool('platform_execute',dict(action='users.create',request_id='admin',body={'name':'illegal'}))
        assert denied.is_error


@pytest.mark.skipif(not shutil.which('node'), reason='Node required')
def test_workbench_delegated_claim_and_publish_use_direct_tools(tmp_path):
    from pathlib import Path
    source = (Path(__file__).parents[1]/'src/task_center/entrypoints/mcp/workbench-v2.html').read_text()
    direct = source[source.index('async function directTask('):source.index('async function intent(')]
    draw = source[source.index('function draw(list,'):source.index('function checkPage(')]
    script = """
const assert=require('node:assert/strict')
const config={work:true,tools:['claim_task_direct','publish_task','create_task_intent']}
const calls=[],buttons=new Map(),ui=zh=>zh,advertised=n=>config.tools.includes(n)
const node=()=>({append(){},replaceChildren(){}}),list=node(),$=node,link=node,history=node
const button=(label,fn)=>buttons.set(label,fn),canCall=true,verbs={start_here:'开始'}
const query={},names={},kinds={},cursor=null,batchChosen=new Map(),batchAvailable=()=>false
const drawFilters=()=>{},drawBatch=()=>{},load=async()=>{},report=()=>{}
const write=async(tool,args)=>{
  calls.push([tool,args])
  return {task_id:args.task_id,version:4,lease_id:'opaque',status:tool==='publish_task'?'todo':'in_progress'}
}
const items=[
  {id:'a',status:'in_progress',version:4,allowed_actions:['start_here','claim_task_direct','submit_results_batch']},
  {id:'b',status:'draft',version:3,allowed_actions:['publish']}
]
""" + direct + draw + """
;(async()=>{
  draw(list,items,items)
  assert.deepEqual(calls,[])
  assert(!buttons.has('开始'))
  await buttons.get('在此对话领取')()
  await buttons.get('直接发布')()
  assert.deepEqual(calls,[['claim_task_direct',{task_id:'a',expected_version:4}],
                          ['publish_task',{task_id:'b',expected_version:3}]])
  config.tools=['create_task_intent']
  buttons.clear()
  draw(list,items,items)
  assert(buttons.has('开始')&&!buttons.has('在此对话领取')&&!buttons.has('直接发布'))
})().catch(e=>{console.error(e);process.exitCode=1})
"""
    subprocess.run(['node', '-'], input=script, text=True, check=True, cwd=tmp_path, timeout=10)
