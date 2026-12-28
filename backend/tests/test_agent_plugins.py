import io
import json
import os
import shutil
import subprocess
import zipfile

import pytest

from task_center.agent_plugins import CLIENTS, VERSION, plugin_bytes

BASE = 'https://tasks.example.org'


@pytest.fixture(autouse=True)
def isolated_signing_key(tmp_path, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE',str(tmp_path/'plugins.ed25519'))



@pytest.mark.parametrize('name', CLIENTS)
def test_plugin_archive(name, tmp_path):
    data = plugin_bytes(name, BASE)
    assert data == plugin_bytes(name, BASE)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(tmp_path)
    client = CLIENTS[name]
    if client == 'claude':
        manifest = json.loads((tmp_path/'manifest.json').read_bytes())
        assert manifest['server']['entry_point'] == 'bridge.cjs'
        root = tmp_path
    elif client in ('codebuddy-ide', 'cursor'):
        root = tmp_path/'plugins/devflow'
        assert not (root/'.mcp.json').exists()
        assert (tmp_path/'install.cmd').is_file()
    else:
        directory = '.agents/plugins' if client == 'codex' else '.codebuddy-plugin'
        market = json.loads((tmp_path/directory/'marketplace.json').read_bytes())
        source = market['plugins'][0]['source']
        root = tmp_path/(source['path'] if client == 'codex' else source)
        manifest = json.loads((root/f'.{client}-plugin/plugin.json').read_bytes())
        assert (root/manifest['skills']/'devflow/SKILL.md').is_file()
        assert json.loads((root/manifest['mcpServers']).read_bytes())['mcpServers']['devflow']['command'] == 'node'
    assert f"const version = '{VERSION}'" in (root/'bridge.cjs').read_text(encoding='utf-8')
    if client in ('codex','claude','codebuddy'):
        assert manifest['version']==VERSION
    guide = (root/'skills/devflow/references/delivery-review.md').read_text(encoding='utf-8')
    assert 'Humanizer-zh' in guide and 'blader/humanizer' in guide and 'MIT' in guide
    assert json.loads((root/'platform.json').read_bytes()) == {'base_url': BASE, 'client': client}
    instructions = (root/'instructions.md').read_text(encoding='utf-8')
    assert BASE+'/automation' in instructions
    for name in ('tasks.claim_start','tasks.submit_own','tasks.record_completed','tasks.dispatch_operations'):
        assert name in instructions
    assert '本人要求接任务或交给订阅执行时' not in instructions
    if client == 'codex':
        skill = (root/'skills/devflow/SKILL.md').read_text(encoding='utf-8')
        assert instructions in skill and '优先交给 Codex 订阅' in skill
        assert 'dispatch_device_ids' in skill and 'request_run' in skill and '此操作不会新开会话' in skill
        for label, path in [('任务订阅', '/automation'), ('插件与设备', '/feature-01'), ('Codex 自动接力', '/automation?relay=1')]:
            assert f'[{label}]({BASE}{path})' in instructions


@pytest.mark.parametrize('url', ['https://a:b@devflow', 'https://x/path', 'http://x?token=a', 'file:///tmp'])
def test_invalid_plugin_origin(url):
    with pytest.raises(ValueError):
        plugin_bytes('codex.zip', url)


@pytest.mark.skipif(not shutil.which('node'), reason='Node.js required for MCP bridge')
def test_node_bridge_trust_permissions_and_forwarding(tmp_path):
    base = 'http://192.168.1.105:8000'
    with zipfile.ZipFile(io.BytesIO(plugin_bytes('codex.zip', base))) as archive:
        archive.extractall(tmp_path)
    env = {**os.environ, 'HOME': str(tmp_path), 'USERPROFILE': str(tmp_path)}
    key = tmp_path/'key'
    key.write_text('secret-value')
    key.chmod(0o600)
    setup = ['node', 'setup.cjs', str(key)]
    options = dict(cwd=tmp_path, env=env, capture_output=True, timeout=10)
    assert subprocess.run(setup, **options).returncode != 0
    subprocess.run([*setup, '--trust-http='+base], check=True, **options)
    assert 'secret-value' not in (tmp_path/'.devflow/plugins/codex.json').read_text()
    (tmp_path/'mock.cjs').write_text("""
global.fetch = async (url, options) => {
  const { headers, body, redirect } = options
  const msg = JSON.parse(body)
  if (url !== 'http://192.168.1.105:8000/mcp/' || headers.Authorization !== 'Bearer secret-value'
      || redirect !== 'error') throw Error()
  if (msg.id === 2 && headers['MCP-Protocol-Version'] !== '2025-11-25') throw Error()
  if (msg.id === 3 && (headers['Mcp-Name'] !== 'ui://devflow/tasks'
      || headers['Mcp-Method'] !== 'resources/read'
      || headers['MCP-Protocol-Version'] !== '2026-07-28')) throw Error()
  return {ok:true,json:async()=>({jsonrpc:'2.0',id:msg.id,result:{protocolVersion:'2025-11-25'}})}
}
""")
    messages = [
        {'id': 1, 'method': 'initialize'},
        {'id': 2, 'method': 'tools/list'},
        {'id': 3, 'method': 'resources/read', 'params': {'uri': 'ui://devflow/tasks',
         '_meta': {'io.modelcontextprotocol/protocolVersion': '2026-07-28'}}},
    ]
    def run():
        request = ''.join(json.dumps({'jsonrpc': '2.0', **m})+'\n' for m in messages)
        result = subprocess.run(['node', '-r', './mock.cjs', 'plugins/devflow/bridge.cjs'],
                                input=request.encode(), check=True, **options)
        assert b'secret-value' not in result.stdout + result.stderr
        return [json.loads(line) for line in result.stdout.splitlines()]
    responses = run()
    assert [r['id'] for r in responses if 'result' in r] == [1, 2, 3]
    assert base+'/automation' in responses[0]['result']['instructions']
    if os.name != 'nt':
        key.chmod(0o644)
        assert run()[0]['error']['message'] == 'DEVFLOW_FILE_PERMISSIONS'


def test_key_is_private_and_concurrent_first_loads_agree(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from task_center.plugin_signing import signature
    with ThreadPoolExecutor(4) as pool:
        proofs = list(pool.map(lambda _:signature({'a':1}), range(8)))
    assert all(p==proofs[0] for p in proofs)
    key = tmp_path/'plugins.ed25519'
    assert len(key.read_bytes()) == 32
    if os.name != 'nt':
        key.chmod(0o644)
        with pytest.raises(ValueError,match='PLUGIN_KEY_PERMISSIONS'):
            signature({'a':1})


@pytest.mark.skipif(not shutil.which('node'),reason='Node.js required')
def test_detached_verification_of_claude_extension(tmp_path):
    from task_center.agent_plugins import ROOT, VERSION, release
    meta = release('claude.mcpb',BASE)
    extension = tmp_path/'claude.mcpb'
    proof = tmp_path/'signature.json'
    proof.write_text(json.dumps(meta['signature']))
    extension.write_bytes(plugin_bytes('claude.mcpb',BASE))
    command = ['node',str(ROOT/'verify.cjs'),str(extension),str(proof),meta['signature']['fingerprint'],BASE,VERSION]
    subprocess.run(command,check=True,timeout=10)
    assert subprocess.run([*command[:-1],'9.9.9'],timeout=10).returncode
    extension.write_bytes(extension.read_bytes()+b'modified')
    assert subprocess.run(command,timeout=10).returncode


@pytest.mark.skipif(not shutil.which('node'), reason='Node.js required for MCP bridge')
def test_app_upload_security_retries_and_cleanup(tmp_path):
    with zipfile.ZipFile(io.BytesIO(plugin_bytes('claude.mcpb', BASE))) as archive:
        archive.extractall(tmp_path)
    script = tmp_path/'test.cjs'
    script.write_text(r"""
const assert = require('node:assert/strict')
const crypto = require('node:crypto')
let key='fixture', expires, pending=false, owned=true, external=true
const timeout = global.setTimeout
global.setTimeout=(fn,ms,...rest)=>{
  if(ms===180000)expires=fn
  return timeout(fn,ms,...rest)
}
require('./pairing.cjs').credential=()=>key
const {canUpload,uploader}=require('./upload.cjs')
const tools = ['prepare_upload','complete_upload','get_task','get_workbench'].map(name=>({name}))
assert.equal(canUpload(tools),false)
tools.at(-1)._meta={'devflow/workbenchMode':'interactive'}
assert.equal(canUpload(tools),true)
assert.equal(canUpload(tools.slice(1)),false)
const controller=new AbortController()
const {upload}=uploader(controller.signal)
const first={request_id:'one',task_id:'task',lease_id:'lease',filename:'报告.docx',
  content_type:'application/octet-stream',size:6,offset:0,data_base64:'YWJj',final:false}
const last={...first,offset:3,data_base64:'ZGVm',final:true}
const route='/api/v1/agent/uploads/id'
const receipts=[], sent=[], calls=[]
const rpc=async(name,args)=>{
  calls.push(name)
  if(pending)await new Promise(resolve=>setImmediate(resolve))
  let data
  if(name==='get_task')data={execution_lease:{owned_by_me:owned,lease_id:'lease'}}
  else if(name==='prepare_upload'){
    receipts.push(args)
    data={upload_id:'id',method:'PUT',upload_url:external?'https://other.invalid'+route:route}
  } else if(name==='complete_upload')data={upload_id:'id',ready:true,file_id:'file'}
  else throw Error('forbidden')
  return {structuredContent:{ok:true,data}}
}
global.fetch=async(url,opts)=>{
  const chunks=[]
  for await(const chunk of opts.body) chunks.push(chunk)
  sent.push({url,redirect:opts.redirect,method:opts.method,body:Buffer.concat(chunks).toString()})
  if(sent.length===1)throw Error('sensitive upstream detail')
  return {ok:true,json:async()=>({received:true,upload_id:'id'})}
}
const send=async args=>(await upload(args,key,rpc)).structuredContent
;(async()=>{
  for(const bad of [{path:'/tmp/x'},{url:'https://other.invalid'},{filename:'../x'},
    {filename:'C:\\temp'},{content_type:'text/plain\r\nx'},{size:104857601},
    {data_base64:'AAAA='},{final:true},{data_base64:'A'.repeat(131076)}]){
    assert.equal((await send({...first,...bad})).code,'INVALID_CHUNK')
  }
  assert.equal(calls.length,0)
  owned=false
  assert.equal((await send(first)).code,'LEASE_INVALID')
  owned=true
  pending=true
  const inflight=send(first)
  assert.equal((await send(first)).code,'UPLOAD_BUSY')
  assert.equal((await inflight).data.received,3)
  pending=false
  expires()
  assert.equal((await send(last)).code,'UPLOAD_RESTART')
  assert.equal((await send(first)).data.received,3)
  key='changed'
  assert.equal((await send(last)).code,'UPLOAD_RESTART')
  assert.equal((await send(first)).data.received,3)
  assert.equal((await send({...first,data_base64:'YWFh'})).code,'UPLOAD_RESTART')
  assert.equal((await send(first)).data.received,3)
  assert.equal((await send(last)).code,'UPLOAD_FAILED')
  assert.equal(sent.length,0)
  external=false
  const failure=await send(last)
  assert.equal(failure.code,'UPLOAD_FAILED')
  assert.ok(!JSON.stringify(failure).includes('sensitive'))
  for(let i=0;i<2;i++)assert.deepEqual((await send(last)).data,{ready:true,file_id:'file'})
  assert.equal(new Set(receipts.map(r=>r.request_id)).size,1)
  assert.equal(receipts[0].sha256,crypto.createHash('sha256').update('abcdef').digest('hex'))
  assert.equal(sent.length,2)
  assert.deepEqual(sent[1],{url:'https://tasks.example.org'+route,redirect:'error',method:'PUT',body:'abcdef'})
  assert.equal(calls.filter(n=>n==='complete_upload').length,1)
  let total=0
  const digest=crypto.createHash('sha256')
  global.fetch=async(url,opts)=>{
    for await(const chunk of opts.body) {
      assert.ok(chunk.length<=98304)
      total+=chunk.length
      digest.update(chunk)
    }
    return {ok:true,json:async()=>({received:true,upload_id:'id'})}
  }
  const size=100*1024*1024
  const block=Buffer.alloc(98304,0x41)
  for(let offset=0;offset<size;offset+=block.length){
    const part=block.subarray(0,size-offset)
    const final=offset+part.length===size
    const out=await send({...first,request_id:'large',offset,size,final,data_base64:part.toString('base64')})
    if(final)assert.ok(out.data.ready)
    else assert.equal(out.data.received,offset+part.length)
  }
  assert.equal(total,size)
  assert.equal(receipts.at(-1).sha256,digest.digest('hex'))
  controller.abort()
  assert.equal((await send(first)).code,'LEASE_INVALID')
})().catch(e=>{console.error(e);process.exitCode=1})
""")
    subprocess.run(['node', str(script)], cwd=tmp_path, check=True, timeout=10)
