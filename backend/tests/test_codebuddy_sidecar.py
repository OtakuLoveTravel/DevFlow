"""Exercise the signed sidebar locally, with a restricted VS Code host and MCP stub."""
import hashlib
import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest
from task_center.agent_plugins import ROOT, VERSION, release, workbench_vsix

BASE = 'https://tasks.example.org'
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='Node required')


@pytest.fixture
def unpacked(monkeypatch,tmp_path):
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE',str(tmp_path/'plugins.ed25519'))
    vsix = workbench_vsix(BASE)
    with zipfile.ZipFile(io.BytesIO(vsix)) as archive:
        archive.extractall(tmp_path)
    package = json.loads((tmp_path/'extension/package.json').read_bytes())
    assert package['extensionKind'] == ['ui']
    assert package['contributes']['views']['devflow'][0]['type'] == 'webview'
    assert package['capabilities']['untrustedWorkspaces']['supported'] is False
    return vsix


def test_signed_sidebar(unpacked,tmp_path):
    details = release('codebuddy-ide.zip',BASE)['sidecar']
    assert details['url']==BASE+'/agent-subscription/plugins/codebuddy-ide/workbench.vsix'
    assert hashlib.sha256(unpacked).hexdigest()==details['sha256']
    archive = tmp_path/'workbench.vsix'
    proof = tmp_path/'proof.json'
    archive.write_bytes(unpacked)
    proof.write_text(json.dumps(details['signature']))
    subprocess.run(['node',str(ROOT/'verify.cjs'),str(archive),str(proof),
                    details['signature']['fingerprint'],BASE,VERSION],check=True,timeout=10)
    assert 'sidecar' not in release('codebuddy.zip',BASE)


def test_webview_restricted_transport(unpacked,tmp_path):
    plugin = tmp_path/'extension'
    mock = plugin/'node_modules/vscode'
    mock.mkdir(parents=True)
    (mock/'index.js').write_text('module.exports=globalThis.testHost')
    config = tmp_path/'.devflow/plugins'
    config.mkdir(parents=True)
    key = tmp_path/'secret.key'
    key.write_text('local-test-only')
    descriptor = config/'codebuddy-ide.json'
    descriptor.write_text(json.dumps({'base_url':BASE, 'key_file':str(key)}))
    key.chmod(0o600)
    descriptor.chmod(0o600)
    test = plugin/'mock-host.cjs'
    test.write_text("""
const assert = require('node:assert/strict')
const fs = require('node:fs')
const base = 'https://tasks.example.org'
const calls = [], replies = [], links = []
let provider, refresh, receive, work=false, account=false
globalThis.testHost = {
  window:{registerWebviewViewProvider(id,p) {provider=p}},
  commands:{registerCommand(id,f) {refresh=f}},
  env:{openExternal: async url => {links.push(url);return true}},
  Uri:{parse:url=>url}
}
globalThis.fetch=async(url,opts)=>{
  assert.equal(url,base+'/mcp/')
  assert.equal(opts.redirect,'error')
  assert.equal(opts.headers.Authorization,'Bearer local-test-only')
  const {method,id,params} = JSON.parse(opts.body)
  calls.push(params.name||method)
  const workNames=['get_task','update_progress','submit_result','renew_claim','release_claim',
    'prepare_upload','complete_upload','claim_task','device_heartbeat']
  if(account && method==='tools/list')return {ok:true,json:async()=>({id,jsonrpc:'2.0',
    result:{tools:['platform_catalog','platform_query','platform_execute','platform_receipt'].map(name=>({name}))}})}
  if(work && method==='tools/list')return {ok:true,json:async()=>({id,jsonrpc:'2.0',
    result:{tools:[{name:'get_workbench',_meta:{'devflow/workbenchMode':'interactive'}},
      ...workNames.map(name=>({name}))]}})}
  const result = method === 'tools/list'
    ? {tools:['get_workbench','list_projects','claim_task','create_task_intent'].map(name=>({name}))}
    : {structuredContent:{ok:true,data:{items:[]}}}
  return {ok:true,json:async()=>({id,jsonrpc:'2.0',result})}
}
const web = {postMessage:msg=>replies.push(msg),
  onDidReceiveMessage:f=>{receive=f;return {dispose(){}}}}
const send=(method,params={})=>receive({jsonrpc:'2.0',id:42,method,params})
;(async()=>{
  require('./sidecar.cjs').activate({subscriptions:[],extension:{packageJSON:{version:'1.0.0'}}})
  await provider.resolveWebviewView({webview:web,onDidDispose(){}})
  assert.deepEqual(web.options.localResourceRoots,[])
  assert.equal(web.options.enableCommandUris,false)
  assert.ok(web.html.includes("default-src 'none'"))
  assert.ok(web.html.includes('acquireVsCodeApi()'))
  assert.ok(!web.html.includes('parent.postMessage('))
  assert.ok(!web.html.includes('__DEVFLOW_HOST__'))
  assert.ok(web.html.includes('"create":false'))
  assert.equal((web.html.match(/<script nonce=/g)||[]).length,1)
  fs.writeFileSync('rendered.html',web.html)
  await send('ui/initialize')
  await send('ui/notifications/initialized')
  assert.equal(replies.at(-1).method,'ui/notifications/tool-result')
  await send('tools/call',{name:'list_projects',arguments:{}})
  for(const name of ['create_task','claim_task','device_heartbeat','exec','resources/read']) {
    await send('tools/call',{name})
    assert.ok(replies.at(-1).error)
  }
  for(const url of ['command:evil','file:///tmp/test','https://evil.test/automation',
    base+'/automation?intent=bad',base+'/automation?next=evil',base+'/automation@evil',
    base+'/office?task=',base+'/office?task=a&next=redirect',base+'/office?task=../a',
    base+'/feature-01?next=evil',base+'/api/v1/integrations/help?lang=en-US&next=evil',
    base+'/api/v1/integrations/help?lang=zh-CN#unknown',base+'/api/v1/integrations/help?lang=fr',
    base+'/feature-01',base+'/api/v1/integrations/help?lang=zh-CN',base+'/api/v1/integrations/help?lang=en-US#feedback',
    base+'/office?task=TC_1-2',base+'/automation',base+'/automation?intent='+'a'.repeat(64)]) await send('ui/open-link',{url})
  assert.deepEqual(links,[base+'/feature-01',base+'/api/v1/integrations/help?lang=zh-CN',
    base+'/api/v1/integrations/help?lang=en-US#feedback',base+'/office?task=TC_1-2',base+'/automation',base+'/automation?intent='+'a'.repeat(64)])
  assert.deepEqual(calls,['tools/list','get_workbench','list_projects'])
  assert.ok(!JSON.stringify([web.html,replies]).includes('local-test-only'))
  work=true
  await refresh()
  assert.ok(web.html.includes('"work":true'))
  for(const name of ['get_task','update_progress','submit_result','renew_claim','release_claim']){
    await send('tools/call',{name})
    assert.equal(calls.at(-1),name)
  }
  for(const name of ['prepare_upload','complete_upload','claim_task','device_heartbeat']){
    await send('tools/call',{name})
    assert.equal(replies.at(-1).error.code,-32601)
  }
  await send('tools/call',{name:'upload_output',arguments:{path:'/tmp/x'}})
  assert.equal(replies.at(-1).result.structuredContent.code,'INVALID_CHUNK')
  account=true
  await refresh()
  assert.ok(web.html.includes('platform_catalog') && !web.html.includes('platform_execute'))
  assert.ok(web.html.includes('acquireVsCodeApi()') && !web.html.includes('parent.postMessage('))
  assert.ok(!web.html.includes('local-test-only') && !web.html.includes('__DEVFLOW_HOST__'))
  assert.equal((web.html.match(/<script nonce=/g)||[]).length,1)
  await send('ui/initialize')
  await send('ui/notifications/initialized')
  assert.equal(calls.at(-1),'platform_catalog')
  await send('tools/call',{name:'platform_query',arguments:{action:'tasks.list',limit:5,offset:0,query:{mine_view:'pending'}}})
  assert.equal(calls.at(-1),'platform_query')
  const before=calls.length
  for(const params of [{name:'platform_execute'},{name:'claim_task'},{name:'platform_query',arguments:{action:'users.list'}},
    {name:'platform_query',arguments:{action:'tasks.list',limit:10,offset:0,query:{mine_view:'pending'}}},
    {name:'platform_query',arguments:{action:'tasks.list',limit:5,offset:0,query:{mine_view:'all',user_id:'other'}}}]){
    await send('tools/call',params)
    assert.equal(replies.at(-1).error.code,-32601)
  }
  assert.equal(calls.length,before)
  links.length=0
  for(const path of ['/mine','/leave','/tasks/T1','/tasks/..','/tasks/a%2Fb','/mine?user=other','/api/v1/users'])
    await send('ui/open-link',{url:base+path})
  assert.deepEqual(links,[base+'/mine',base+'/leave',base+'/tasks/T1'])
  fs.unlinkSync(require('path').join(require('os').homedir(),'secret.key'))
  await refresh()
  assert.ok(!web.html.includes('acquireVsCodeApi()'))
})().catch(e=>{console.error(e);process.exitCode=1})
""")
    subprocess.run(['node',str(test)],cwd=plugin,env={**os.environ,'HOME':str(tmp_path),
                   'USERPROFILE':str(tmp_path)},timeout=15,check=True)


def test_http_download_and_signature_match_v2(unpacked, monkeypatch):
    from fastapi.testclient import TestClient
    from task_center.main import app
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL',BASE)
    client = TestClient(app)
    manifest = client.get('/agent-subscription/v2/manifest.json').json()
    sidecar = next(item for item in manifest['plugins'] if item['client']=='codebuddy-ide')['sidecar']
    path = sidecar['url'].removeprefix(BASE)
    assert client.get(path).content == unpacked
    assert client.get(path+'.signature.json').json() == sidecar['signature']
