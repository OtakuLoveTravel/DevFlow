"""Exercise actual HTTP MCP with official SDK; never prints the generated secret."""
import asyncio,hashlib,json,time,os
from datetime import date
import httpx,httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
BASE=os.getenv('TASK_CENTER_TEST_URL','http://127.0.0.1:8000')
async def main():
 with httpx.Client(base_url=BASE,timeout=30) as web:
  login=web.post('/api/v1/auth/login',json={'email':'admin@example.local','password':'Admin123!'});login.raise_for_status();web.headers['X-CSRF-Token']=login.json()['csrf_token']
  r=web.post('/api/v1/tasks',json={'title':'MCP在线闭环验收','type':'document','project_id':'project-platform','owner_team_id':'team-dev','assignee_id':'alice','acceptor_id':'admin','acceptance_criteria':'实际在线MCP上传和送验，保留证据','require_file':True,'deliverable':'MCP上传的结果文件及测试证据'});r.raise_for_status();task=r.json()
  r=web.post('/api/v1/tasks/'+task['id']+'/publish',json={'expected_version':task['version']});r.raise_for_status();task=r.json()
  scopes=['tasks:read','tasks:create','tasks:claim','tasks:write','worklogs:write','files:read','files:write','results:submit']
  r=web.post('/api/v1/agent-credentials',json={'name':'在线验收临时Agent','user_id':'alice','project_ids':['project-platform'],'scopes':scopes,'expires_in_days':1});r.raise_for_status();cred=r.json();token=cred['token']
  try:
   async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+token},follow_redirects=True,timeout=30) as http:
    async with streamable_http_client(BASE+'/mcp/',http_client=http) as streams:
     async with ClientSession(*streams) as client:
      await client.discover();tools=await client.list_tools()
      async def call(name,args):
       r=await client.call_tool(name,args)
       assert not r.is_error,(name,r.structured_content)
       return r.structured_content['data']
      mine=await call('list_my_tasks',{})
      follow=await call('create_task',{'request_id':'new-followup','task':{'title':'MCP自动新增后续草稿','project_id':'project-platform','owner_team_id':'team-dev','type':'development'}})
      assert follow['status']=='draft'
      claim=await call('claim_task',{'request_id':'claim','task_id':task['id'],'expected_version':task['version']})
      lease=claim['lease_id'];version=claim['version']
      progress=await call('update_progress',{'request_id':'progress','task_id':task['id'],'lease_id':lease,'expected_version':version,'progress':75,'note':'通过真实网络回填进度'})
      work=await call('log_work',{'request_id':'work','task_id':task['id'],'lease_id':lease,'work_date':date.today().isoformat(),'minutes':15,'note':'真实MCP验收样例'})
      content='真实在线MCP产出证据\n本文件为合成验收材料。'.encode()
      upload=await call('prepare_upload',{'request_id':'prepare','task_id':task['id'],'lease_id':lease,'filename':'mcp-result.txt','size':len(content),'sha256':hashlib.sha256(content).hexdigest(),'content_type':'text/plain'})
      r=await http.put(BASE+upload['upload_url'],content=content);r.raise_for_status()
      ready=await call('complete_upload',{'request_id':'complete','upload_id':upload['upload_id'],'lease_id':lease})
      args={'request_id':'submit','task_id':task['id'],'lease_id':lease,'expected_version':progress['version'],'summary':'真实在线MCP已完成任务并上传文件，申请人工验收','file_ids':[ready['file_id']],'worklog_ids':[work['id']],'test_evidence':'tools/list、读写、租约、上传、送验全流程通过'}
      result=await call('submit_result',args);replayed=await call('submit_result',args)
      assert result==replayed and result['status']=='pending_review'
      forbidden=await client.call_tool('get_task',{'task_id':'demo-task-5'});assert forbidden.is_error
      print(json.dumps({'protocol':client.protocol_version,'tool_count':len(tools.tools),'created_draft':follow['status'],'execution_status':result['status'],'delivery_id':result['delivery_id'],'replay_equal':result==replayed,'cross_project_denied':forbidden.is_error},ensure_ascii=False,indent=2))
  finally:
   web.delete('/api/v1/agent-credentials/'+cred['id']).raise_for_status()
asyncio.run(main())
