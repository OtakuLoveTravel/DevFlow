"""Provider event normalization; no provider credentials reach persisted events."""
import json
import os
from pathlib import Path
from urllib.parse import urlparse
import httpx
from task_center.core.errors import AppError
from task_center.integrations.records import Setting
from task_center.task_types import TASK_TYPES

DEFAULT_HOSTS=['api.openai.com','api.anthropic.com']
TOOLS=[
 {'name':'draft_tasks','description':'仅创建或更新当前会话待确认暂存内容，不会写入真实任务表。人工确认后才创建真实任务草稿，模型不得代确认或发布。可设置任务负责人owner_ids、执行人assignee_id、协作者collaborator_ids及截止日期due_date；这些草稿字段操作不等于发布、改派已发布任务或验收。修改尚未确认的暂存草稿传draft_id（task_id仅兼容暂存编号，真实Task编号禁止），不覆盖人工锁。清空执行人/验收人/日期用null，清空协作者用[]；任务负责人必须保留至少一人。交付要求、验收标准均可选；不要求预计开始或手填工时。','parameters':{'type':'object','additionalProperties':False,'properties':{'drafts':{'type':'array','minItems':1,'maxItems':30,'items':{'type':'object','additionalProperties':False,'properties':{
  'draft_id':{'type':'string','minLength':1},'task_id':{'type':'string','minLength':1},'title':{'type':'string','minLength':1,'maxLength':300},'description':{'type':'string'},'acceptance_criteria':{'type':'string'},'deliverable':{'type':'string'},'type':{'type':'string','enum':[*TASK_TYPES,'file']},'evidence':{'type':'array','items':{'type':'string'}},
  'owner_ids':{'type':'array','minItems':1,'maxItems':100,'uniqueItems':True,'items':{'type':'string','minLength':1}},'assignee_id':{'type':['string','null']},'collaborator_ids':{'type':'array','maxItems':100,'uniqueItems':True,'items':{'type':'string','minLength':1}},'acceptor_id':{'type':['string','null']},
  'due_date':{'type':['string','null'],'pattern':'^\\d{4}-\\d{2}-\\d{2}$'},'priority':{'type':'string','enum':['low','normal','high','urgent']},'execution_mode':{'type':'string','enum':['standard','remote']},'require_file':{'type':'boolean'},'fields':{'type':'object'}
 },'anyOf':[{'required':['title']},{'required':['draft_id']},{'required':['task_id']}]}}},'required':['drafts']}},
 {'name':'recommend_assignees','description':'按项目权限、技能、容量与可用性推荐负责人，不派发。','parameters':{'type':'object','properties':{'skills':{'type':'array','items':{'type':'string'}}}}},
 {'name':'list_my_tasks','description':'查询本人可见任务。','parameters':{'type':'object','properties':{'status':{'type':'string'}}}},
 {'name':'get_task','description':'读取授权工单详情。','parameters':{'type':'object','properties':{'task_id':{'type':'string'}},'required':['task_id']}}
]

TOOLS.extend([
 {'name':'update_progress','description':'更新当前用户获准任务的进展或阻塞，不改变验收状态。每条用户消息对同一任务只执行一次。','parameters':{'type':'object','properties':{'task_id':{'type':'string'},'expected_version':{'type':'integer'},'progress':{'type':'integer','minimum':0,'maximum':100},'note':{'type':'string'},'blocked_reason':{'type':'string'},'blocked_until':{'type':'string'}},'required':['task_id','expected_version','progress']}},
 {'name':'log_work','description':'登记当前用户本人实际工时；有started_at和ended_at带时区真实起止时服务端计算分钟并合并重叠区间，无区间须提供minutes。' ,'parameters':{'type':'object','properties':{'task_id':{'type':'string'},'work_date':{'type':'string'},'minutes':{'type':'integer','minimum':1,'maximum':1440},'started_at':{'type':'string'},'ended_at':{'type':'string'},'note':{'type':'string'}},'required':['task_id','work_date']}},
 {'name':'submit_result','description':'创建交付版本并送人工验收，必须提供说明与获准产出文件/证据；不会自行验收。','parameters':{'type':'object','properties':{'task_id':{'type':'string'},'expected_version':{'type':'integer'},'summary':{'type':'string'},'file_ids':{'type':'array','items':{'type':'string'}},'links':{'type':'array','items':{'type':'object','properties':{'kind':{'type':'string'},'url':{'type':'string'}}}},'test_evidence':{'type':'string'},'delivery_review':{'type':'string','minLength':1,'maxLength':500,'description':'记录本轮交付前实际审校的内容、调整和未核实项，不得虚构通过。'},'worklog_ids':{'type':'array','items':{'type':'string'}}},'required':['task_id','expected_version','summary']}}
])


def config_defaults():
    custom=os.getenv('LLM_BASE_URL','').rstrip('/')
    model=os.getenv('LLM_MODEL','Qwen3.8' if custom else '')
    allowed_models=[m.strip() for m in os.getenv('LLM_MODELS',model).split(',') if m.strip()]
    if model and model not in allowed_models: allowed_models.insert(0,model)
    host=urlparse(custom).hostname
    return {'providers':[{'name':'openai','base_url':custom or 'https://api.openai.com/v1','models':allowed_models,'api_key_env':'LLM_API_KEY' if custom else 'OPENAI_API_KEY','api_key_file':'','api_mode':os.getenv('LLM_API_MODE','responses')},{'name':'anthropic','base_url':'https://api.anthropic.com/v1','models':[],'api_key_env':'ANTHROPIC_API_KEY','api_key_file':'','api_mode':'messages'}],'default_provider':'openai','default_model':model,'timeout_seconds':60,'max_concurrency':2,'allowed_hosts':list(dict.fromkeys(DEFAULT_HOSTS+([host] if host else []))),'allow_sensitive':False,'sensitive_grants':[]}


def model_config(db):
    row=db.get(Setting,'model_config')
    return row.value if row else config_defaults()


def get_secret(provider):
    key=os.getenv(provider.get('api_key_env',''),'')
    if not key and provider.get('api_key_file'):
        try: key=Path(provider['api_key_file']).read_text().strip()
        except OSError: pass
    return key


def public_config(db):
    config=dict(model_config(db)); config['providers']=[dict(p,configured=bool(get_secret(p))) for p in config.get('providers',[])]
    return config


def resolve_provider(config,name=None,model=None):
    name=name or config.get('default_provider')
    provider=next((p for p in config.get('providers',[]) if p.get('name')==name),None)
    if not provider: raise AppError('MODEL_NOT_CONFIGURED','尚未配置当前供应商',503)
    model=model or config.get('default_model')
    if not model or model not in provider.get('models',[]): raise AppError('MODEL_NOT_ALLOWED','请选择管理员允许使用的模型',400)
    parsed=urlparse(provider.get('base_url',''))
    if parsed.hostname not in config.get('allowed_hosts',[]): raise AppError('MODEL_HOST_FORBIDDEN','模型请求地址未获批准',403)
    if parsed.scheme!='https' and not (parsed.scheme=='http' and parsed.hostname not in DEFAULT_HOSTS): raise AppError('MODEL_HOST_FORBIDDEN','模型地址须使用 HTTPS；内网明确授权地址可使用 HTTP',403)
    if not get_secret(provider): raise AppError('MODEL_NOT_CONFIGURED','模型访问密钥尚未配置',503)
    return provider,model


def _openai_input(messages):
    result=[]
    for message in messages:
        if message.get('tool_call'):
            c=message['tool_call']; result.append({'type':'function_call','call_id':c['id'],'name':c['name'],'arguments':json.dumps(c['arguments'],ensure_ascii=False)})
        elif message.get('tool_result'):
            c=message['tool_result']; result.append({'type':'function_call_output','call_id':c['id'],'output':json.dumps(c['output'],ensure_ascii=False)})
        else: result.append({'role':message['role'],'content':message['content']})
    return result


def _chat_input(messages):
    result=[]
    for message in messages:
        if message.get('tool_call'):
            c=message['tool_call']; call={'id':c['id'],'type':'function','function':{'name':c['name'],'arguments':json.dumps(c['arguments'],ensure_ascii=False)}}
            if result and result[-1].get('tool_calls'): result[-1]['tool_calls'].append(call)
            else: result.append({'role':'assistant','content':None,'tool_calls':[call]})
        elif message.get('tool_result'):
            c=message['tool_result']; result.append({'role':'tool','tool_call_id':c['id'],'content':json.dumps(c['output'],ensure_ascii=False)})
        else: result.append({'role':message['role'],'content':message['content']})
    return result


def _anthropic_input(messages):
    system='\n'.join(m['content'] for m in messages if m.get('role')=='system')
    result=[]
    for m in messages:
        if m.get('role')=='system': continue
        if m.get('tool_call'):
            c=m['tool_call']; role='assistant'; content=[{'type':'tool_use','id':c['id'],'name':c['name'],'input':c['arguments']}]
        elif m.get('tool_result'):
            c=m['tool_result']; role='user'; content=[{'type':'tool_result','tool_use_id':c['id'],'content':json.dumps(c['output'],ensure_ascii=False)}]
        else: role=m['role']; content=[{'type':'text','text':m['content']}]
        if result and result[-1]['role']==role: result[-1]['content']+=content
        else: result.append({'role':role,'content':content})
    return system,result


def stream_provider(config,provider,model,messages,cancel=None,tools=True,on_response=None):
    """Yield text_delta/tool_call/usage from three explicit API modes."""
    base=provider['base_url'].rstrip('/'); key=get_secret(provider); kind=provider['name']; mode=provider.get('api_mode','responses')
    headers={'Content-Type':'application/json'}
    if kind=='anthropic':
        endpoint=base+'/messages'; headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
        system,converted=_anthropic_input(messages)
        payload={'model':model,'system':system,'messages':converted,'max_tokens':4096,'stream':True}
        if tools: payload['tools']=[{'name':t['name'],'description':t['description'],'input_schema':t['parameters']} for t in TOOLS]
    elif mode=='chat_completions':
        endpoint=base+'/chat/completions'; headers['Authorization']='Bearer '+key
        payload={'model':model,'messages':_chat_input(messages),'stream':True,'stream_options':{'include_usage':True}}
        if tools: payload['tools']=[{'type':'function','function':t} for t in TOOLS]
    else:
        endpoint=base+'/responses'; headers['Authorization']='Bearer '+key
        payload={'model':model,'input':_openai_input(messages),'stream':True}
        if tools: payload['tools']=[dict(type='function',**t) for t in TOOLS]
    timeout=max(1,min(int(config.get('timeout_seconds',60)),300))
    partial={}; terminal=False
    try:
        with httpx.Client(timeout=httpx.Timeout(timeout,read=min(timeout,30)),follow_redirects=False) as client:
            with client.stream('POST',endpoint,headers=headers,json=payload) as response:
                if on_response: on_response(response)
                if cancel and cancel(): return
                if response.status_code>=400: raise AppError('MODEL_REQUEST_FAILED',f'模型服务返回 HTTP {response.status_code}，请检查模型、API 模式和授权',502)
                for line in response.iter_lines():
                    if cancel and cancel(): return
                    if not line.startswith('data:'): continue
                    raw=line[5:].strip()
                    if raw=='[DONE]':
                        if mode=='chat_completions': terminal=True
                        break
                    try: event=json.loads(raw)
                    except json.JSONDecodeError: continue
                    if kind=='anthropic':
                        typ=event.get('type')
                        if typ=='content_block_start' and event.get('content_block',{}).get('type')=='tool_use':
                            block=event['content_block']; partial[event.get('index',0)]={'id':block['id'],'name':block['name'],'raw':''}
                        elif typ=='content_block_delta':
                            delta=event.get('delta',{})
                            if delta.get('type')=='text_delta': yield {'type':'text_delta','text':delta.get('text','')}
                            elif delta.get('type')=='input_json_delta' and event.get('index',0) in partial: partial[event.get('index',0)]['raw']+=delta.get('partial_json','')
                        elif typ=='message_stop': terminal=True
                        elif typ=='message_delta' and event.get('usage'): yield {'type':'usage','usage':event['usage']}
                        elif typ=='error': raise AppError('MODEL_REQUEST_FAILED','模型流返回错误',502)
                    elif mode=='chat_completions':
                        if event.get('usage'): yield {'type':'usage','usage':event['usage']}
                        for choice in event.get('choices',[]):
                            if choice.get('finish_reason'): terminal=True
                            delta=choice.get('delta',{})
                            if delta.get('content'): yield {'type':'text_delta','text':delta['content']}
                            for call in delta.get('tool_calls',[]):
                                index=call.get('index',0); value=partial.setdefault(index,{'id':'','name':'','raw':''})
                                value['id']+=call.get('id',''); value['name']+=call.get('function',{}).get('name',''); value['raw']+=call.get('function',{}).get('arguments','')
                    else:
                        typ=event.get('type')
                        if typ=='response.output_text.delta': yield {'type':'text_delta','text':event.get('delta','')}
                        elif typ=='response.output_item.done' and event.get('item',{}).get('type')=='function_call':
                            item=event['item']; partial[item.get('call_id')]= {'id':item.get('call_id'),'name':item.get('name'),'raw':item.get('arguments','{}')}
                        elif typ=='response.completed':
                            terminal=True
                            yield {'type':'usage','usage':event.get('response',{}).get('usage',{})}
                        elif typ=='response.incomplete': raise AppError('MODEL_STREAM_INTERRUPTED','模型输出未完成，已保留部分输出，请重试',502)
                        elif typ in ('error','response.failed'): raise AppError('MODEL_REQUEST_FAILED','模型流返回错误',502)
        if not terminal and not (cancel and cancel()): raise AppError('MODEL_STREAM_INTERRUPTED','模型流在结束事件前中断，已保留部分输出，请重试',502)
        for item in partial.values():
            try: args=json.loads(item['raw'] or '{}')
            except json.JSONDecodeError: raise AppError('MODEL_TOOL_INVALID','模型工具参数不是有效 JSON，草稿已保留',502)
            yield {'type':'tool_call','id':item['id'],'name':item['name'],'arguments':args}
    except httpx.TimeoutException:
        if cancel and cancel(): return
        raise AppError('MODEL_TIMEOUT','模型请求超时，已保留输出，可重试',504)
    except httpx.HTTPError:
        if cancel and cancel(): return
        raise AppError('MODEL_UNAVAILABLE','模型服务暂不可用，已保留输出',502)

    finally:
        if on_response: on_response(None)
