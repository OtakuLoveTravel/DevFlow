"""Exercise actual HTTP MCP with official SDK; never prints the generated secret."""
import asyncio,hashlib,json,os
from io import BytesIO
from urllib.parse import urlsplit
from docx import Document
import httpx,httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
BASE=os.getenv('TASK_CENTER_TEST_URL','http://127.0.0.1:8000').rstrip('/')


def confirm_demo_task(task):
    # Only the synthetic assignee confirms. The agent never receives the browser session.
    with httpx.Client(base_url=BASE, timeout=30, trust_env=False) as alice:
        auth=alice.post('/api/v1/auth/login',json={'email':'alice@example.local','password':'Member123!'})
        auth.raise_for_status()
        url='/api/v1/tasks/'+task['id']
        confirmation=alice.post(url+'/set_ai_execution',headers={'X-CSRF-Token':auth.json()['csrf_token']},
            json=dict(expected_version=task['version'],ai_execution_confirmed=True,
                      ai_instructions='仅验证本机演示任务的文档上传与送验。'))
        confirmation.raise_for_status()
        current=alice.get(url).raise_for_status().json()
        assert current['ai_execution_confirmed'] and current['version'] > task['version']
        return current


def evidence_docx():
    document=Document()
    document.add_heading('演示任务验证记录',level=1)
    document.add_paragraph('使用演示账号确认执行，核对任务版本、领取及进度回填。')
    stream=BytesIO()
    document.save(stream)
    return stream.getvalue()


async def main():
 if urlsplit(BASE).hostname not in {'localhost','127.0.0.1','::1'}:
  raise ValueError('仅可在本机临时演示环境运行')
 with httpx.Client(base_url=BASE,timeout=30,trust_env=False) as web:
  if web.get('/api/v1/demo/availability').raise_for_status().json() != {'enabled':True}:
   raise ValueError('请使用独立演示库')
  login=web.post('/api/v1/auth/login',json={'email':'admin@example.local','password':'Admin123!'});login.raise_for_status();web.headers['X-CSRF-Token']=login.json()['csrf_token']
  r=web.post('/api/v1/tasks',json={'title':'MCP在线闭环验收','type':'document','project_id':'project-platform','customer_id':'demo-customer','owner_team_id':'team-dev','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'实际在线MCP上传和送验，保留证据','require_file':True,'deliverable':'MCP上传的结果文件及测试证据'});r.raise_for_status();task=r.json()
  r=web.post('/api/v1/tasks/'+task['id']+'/publish',json={'expected_version':task['version']});r.raise_for_status();task=r.json()
  scopes=['tasks:read','tasks:create','tasks:claim','tasks:write','files:read','files:write','results:submit']
  r=web.post('/api/v1/agent-credentials',json={'name':'在线验收临时Agent','user_id':'alice','project_ids':['project-platform'],'scopes':scopes,'expires_in_days':1});r.raise_for_status();cred=r.json();token=cred['token']
  try:
   async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+token},follow_redirects=True,timeout=30,trust_env=False) as http:
    async with streamable_http_client(BASE+'/mcp/',http_client=http) as streams:
     async with ClientSession(*streams) as client:
      await client.discover();tools=await client.list_tools()
      async def call(name,args):
       r=await client.call_tool(name,args)
       assert not r.is_error,(name,r.structured_content)
       return r.structured_content['data']
      async def denied(name,args,code):
       reply=await client.call_tool(name,args)
       assert reply.is_error and reply.structured_content['code']==code, (name,code)
      await call('list_my_tasks',{})
      follow=await call('create_task',{'request_id':'new-followup','task':{'title':'MCP自动新增后续草稿','project_id':'project-platform','customer_id':'demo-customer','owner_team_id':'team-dev','type':'development'}})
      assert follow['status']=='draft'
      await denied('claim_task',dict(request_id='before-confirmation',task_id=task['id'],
                   expected_version=task['version']),'NOT_FOUND')
      task=await asyncio.to_thread(confirm_demo_task,task)
      claim=await call('claim_task',{'request_id':'claim','task_id':task['id'],'expected_version':task['version']})
      lease=claim['lease_id'];version=claim['version']
      progress=await call('update_progress',{'request_id':'progress','task_id':task['id'],'lease_id':lease,'expected_version':version,'progress':75,'note':'通过真实网络回填进度'})
      assert 'log_work' not in {tool.name for tool in tools.tools}
      sample=b'Demo text'
      await denied('prepare_upload',dict(request_id='unsupported',task_id=task['id'],lease_id=lease,
                   filename='mcp-result.txt',size=len(sample),sha256=hashlib.sha256(sample).hexdigest(),
                   content_type='text/plain'),'DOCUMENT_FORMAT_UNSUPPORTED')
      content=evidence_docx()
      upload=await call('prepare_upload',dict(request_id='prepare',task_id=task['id'],lease_id=lease,
                   filename='mcp-result.docx',size=len(content),sha256=hashlib.sha256(content).hexdigest(),
                   content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'))
      r=await http.put(BASE+upload['upload_url'],content=content);r.raise_for_status()
      ready=await call('complete_upload',{'request_id':'complete','upload_id':upload['upload_id'],'lease_id':lease})
      args={'request_id':'submit','task_id':task['id'],'lease_id':lease,'expected_version':progress['version'],'summary':'真实在线MCP已完成任务并上传文件，申请人工验收','file_ids':[ready['file_id']],'test_evidence':'tools/list、读写、租约、上传、送验全流程通过'}
      result=await call('submit_result',args);replayed=await call('submit_result',args)
      assert result==replayed and result['status']=='pending_review'
      forbidden=await client.call_tool('get_task',{'task_id':'demo-task-5'})
      assert forbidden.is_error and forbidden.structured_content['code']=='NOT_FOUND'
      print(json.dumps({'protocol':client.protocol_version,'tool_count':len(tools.tools),'created_draft':follow['status'],'execution_status':result['status'],'delivery_id':result['delivery_id'],'replay_equal':result==replayed,'cross_project_denied':forbidden.is_error},ensure_ascii=False,indent=2))
  finally:
   web.delete('/api/v1/agent-credentials/'+cred['id']).raise_for_status()
asyncio.run(main())
