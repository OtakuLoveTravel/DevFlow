"""Public, intentionally narrow MCP tool contracts."""
from __future__ import annotations
from task_center.task_types import TASK_TYPES
from task_center.opc import contract as opc_contract

STRING = {'type': 'string'}
POSITIVE_INT = {'type': 'integer', 'minimum': 1}
TASK_ID = {'type': 'string', 'minLength': 1}
REQUEST = {'type': 'string', 'minLength': 1, 'maxLength': 128}
VERSION = {'type': 'integer', 'minimum': 1}


def schema(properties, required=()):
    return {'type': 'object', 'properties': properties, 'required': list(required), 'additionalProperties': False}


def write(properties, required):
    return schema({'request_id': REQUEST, **properties}, ['request_id', *required])


PAGE = {'cursor': STRING, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}
TASK = {'task_id': TASK_ID}
LEASE = {**TASK, 'lease_id': TASK_ID}
CHANGE = {**LEASE, 'expected_version': VERSION}
LEASE_SECONDS = {'type': 'integer', 'minimum': 60, 'maximum': 1800, 'default': 900}
RELAY = {**TASK, 'relay_id':REQUEST}
WORKSPACE = schema({'workspace_project_id':REQUEST, 'clean':{'type':'boolean','const':True},
    'branch':REQUEST, 'commit':{'type':'string','pattern':'^(?:[a-f0-9]{40}|[a-f0-9]{64})$'},
    'session_id':{'type':'string','pattern':'^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$',
                  'description':'本机当前 CODEX_THREAD_ID，仅用于匹配会话，不能填其他会话或自造 ID。'}},
    ['workspace_project_id','clean','branch','commit','session_id'])
TASK_FIELDS = {
    'title': {'type': 'string', 'minLength': 1, 'maxLength': 300},
    'project_id': TASK_ID, 'owner_team_id': TASK_ID, 'customer_id': {'type':['string','null']},
    'type': {'type': 'string', 'enum': list(TASK_TYPES)},
    'execution_mode': {'type':'string','enum':['standard','remote']},
    'priority': {'type': 'string', 'enum': ['low', 'normal', 'high', 'urgent']},
    'description': STRING, 'acceptance_criteria': {'type':'string','description':'可选完成要求，不影响草稿确认或发布'}, 'deliverable': {'type':'string','description':'可选交付说明，不影响草稿确认或发布'},
    'assignee_id': {'type': ['string', 'null']}, 'acceptor_id': {'type': ['string', 'null']},
    'due_date': {'type': ['string', 'null'], 'description':'最晚完成日期；开始日期由创建时间确定'},
    'require_file': {'type': 'boolean'},
    'fields': {'type': 'object'}, 'owner_ids': {'type':'array','minItems':1,'maxItems':100,'items':TASK_ID}, 'collaborator_ids': {'type': 'array', 'items': TASK_ID},
    'milestone_id': {'type': ['string', 'null']},
    'recommendation_id': {'type': ['string', 'null']},
    'dependency_ids': {'type': 'array', 'items': TASK_ID},
    'source_file_ids': {'type': 'array', 'maxItems': 20, 'items': TASK_ID},
    'template_file_ids': {'type': 'array', 'maxItems': 20, 'items': TASK_ID},
    'source_task_id': {'type': ['string', 'null']},
}
TASK_INPUT = schema(TASK_FIELDS, ['title', 'project_id', 'owner_team_id', 'type'])
DEVICE_KEY = {'type':'string', 'minLength':32, 'maxLength':128}
DEVICE_TEXT = {'type':'string', 'minLength':1, 'maxLength':96}
DELIVERY_FIELDS = {
    **CHANGE, 'summary': {'type': 'string', 'minLength': 1},
    'file_ids': {'type': 'array', 'items': TASK_ID}, 'links': {'type': 'array', 'items': {'type': 'object'}},
    'test_evidence': STRING,
    'quality_warnings': {'type':'array','maxItems':10,'items':{'type':'string','minLength':1,'maxLength':150},
                         'description':'本机审校提示，禁止回传材料原文、文件名、设备路径与凭据。'},
    'delivery_review': {'type':'string','minLength':1,'maxLength':500,
                        'description':'记录本轮交付前实际审校的内容、调整和未核实项，不得虚构通过。'},
}
TOOL_SCHEMAS = {
    'review_delivery': schema({**CHANGE, 'summary':{'type':'string','minLength':1,'maxLength':20000},
                               'file_ids':{'type':'array','maxItems':20,'items':TASK_ID,'uniqueItems':True}},
                              ['task_id','lease_id','expected_version','summary']),
    'device_heartbeat': write({'client':DEVICE_TEXT, 'name':DEVICE_TEXT, 'version':DEVICE_TEXT,
        'enabled':{'type':'boolean'}, 'device_key':DEVICE_KEY,
        'capabilities':{'type':'array','maxItems':16,'items':DEVICE_TEXT}},
        ['client','name','version','enabled','capabilities']),
    'list_devices': schema({}),
    'request_run': write({**TASK, 'device_id':TASK_ID, 'expected_version':VERSION},
                         ['task_id','device_id','expected_version']),
    'cancel_run': write({**TASK, 'run_request_id':TASK_ID}, ['task_id','run_request_id']),
    'report_preflight': write({**TASK, 'run_request_id':TASK_ID, 'device_key':DEVICE_KEY,
                               'retryable':{'type':'boolean'},
                               'reason':{'type':'string','minLength':1,'maxLength':240}},
                              ['task_id','run_request_id','device_key','reason']),
    'get_team_flow': schema({'project_id': TASK_ID, 'task_id':TASK_ID}, ['project_id']),
    'get_node_activity': schema({'project_id': TASK_ID,'run_id':TASK_ID,'node_id':TASK_ID}, ['project_id','run_id','node_id']),
    'get_workbench': schema({**PAGE, 'view': {'type':'string', 'enum':['execute','created','review']},
                             'project_id': TASK_ID, 'customer_id': TASK_ID, 'team_id': TASK_ID,
                             'q': {'type':'string', 'maxLength':200}, 'phase': STRING}),
    'get_task_form_options': schema({'project_id': TASK_ID}, ['project_id']),
    'get_codex_relay': schema({**RELAY,'wait_seconds':{'type':'integer','minimum':0,'maximum':25}}, ['task_id','relay_id']),
    'claim_codex_relay': write({**RELAY,'expected_version':VERSION,'workspace':WORKSPACE,'handoff_id':REQUEST},
                               ['task_id','relay_id','expected_version','workspace']),
    'reserve_codex_successor': write({**CHANGE,'relay_id':REQUEST,'handoff_id':REQUEST},
                                    ['task_id','relay_id','expected_version','lease_id','handoff_id']),
    'get_task_confirmation': schema({'intent_id': {'type':'string','pattern':'^[a-f0-9]{64}$'}}, ['intent_id']),
    'apply_task_decision': write({**TASK, 'expected_version':VERSION,
                                  'action':{'type':'string','enum':['accept','authorize']},
                                  'delivery_id':{'type':['string','null']},
                                  'ai_instructions':{'type':'string','maxLength':30000}},
                                 ['task_id','expected_version','action']),
    'create_task_intent': write({**TASK, 'workspace':WORKSPACE, 'expected_version': VERSION, 'delivery_id': {'type':['string','null']},
                                 'handoff': schema({'handoff_id':TASK_ID,'commit':{'type':'string','pattern':'^(?:[a-f0-9]{40}|[a-f0-9]{64})$'},
                                    'workspace_project_id':TASK_ID,'clean':{'type':'boolean','const':True}},
                                    ['handoff_id','commit','workspace_project_id','clean']),
                                 'action': {'type':'string','enum':['authorize_relay','start_here','resume_here','publish','authorize','revoke','accept','reject','return_accepted']}},
                                ['task_id','expected_version','action']),
    'list_projects': schema(PAGE),
    'list_my_tasks': schema({**PAGE, 'project_id': TASK_ID, 'customer_id': TASK_ID, 'status': {'type': 'array', 'items': STRING}, 'updated_since': STRING}),
    'list_tasks': schema({**PAGE, 'project_id': TASK_ID, 'customer_id': TASK_ID, 'status': {'type':'array','items':STRING}}),
    'get_task': schema(TASK, ['task_id']),
    'list_task_events': schema({**TASK, 'after_event_id': STRING, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100}}, ['task_id']),
    'create_task': write({'task': TASK_INPUT}, ['task']),
    'draft_tasks': write({'project_id': TASK_ID, 'drafts': {'type': 'array', 'minItems': 1, 'maxItems': 50, 'items': schema({'client_item_id': TASK_ID, **TASK_FIELDS}, ['client_item_id', 'title', 'owner_team_id', 'type'])}}, ['project_id', 'drafts']),
    'update_task': write({**CHANGE, 'patch': schema({key: value for key, value in TASK_FIELDS.items() if key not in ('project_id', 'owner_team_id', 'source_task_id','execution_mode')})}, ['task_id', 'expected_version', 'patch']),
    'publish_task': write({**TASK,'expected_version':VERSION}, ['task_id','expected_version']),
    'start_task': write({**TASK,'expected_version':VERSION}, ['task_id','expected_version']),
    'complete_task': write({**TASK,'expected_version':VERSION,'delivery_id':TASK_ID,'reason':STRING}, ['task_id','expected_version','delivery_id']),
    'edit_task': write({**TASK,'expected_version':VERSION,'patch':schema({key:value for key,value in TASK_FIELDS.items() if key not in ('project_id','owner_team_id','source_task_id','execution_mode','owner_ids')})}, ['task_id','expected_version','patch']),
    'recommend_assignees': schema({'project_id': TASK_ID, 'task_id': TASK_ID, 'skills': {'type': 'array', 'items': STRING}, 'due_date': STRING}, ['project_id']),
    'claim_task': write({**TASK, 'device_key':DEVICE_KEY, 'run_request_id':TASK_ID, 'resume_lease_id':TASK_ID,
                         'expected_version': VERSION, 'lease_seconds': LEASE_SECONDS}, ['task_id', 'expected_version']),
    'renew_claim': write({**LEASE, 'lease_version': VERSION, 'lease_seconds': LEASE_SECONDS}, ['task_id', 'lease_id', 'lease_version']),
    'release_claim': write({**LEASE, 'lease_version': VERSION}, ['task_id', 'lease_id', 'lease_version']),
    'update_progress': write({**CHANGE, 'progress': {'type': 'integer', 'minimum': 0, 'maximum': 100}, 'note': STRING, 'blocked_reason': STRING, 'blocked_until': {'type': ['string', 'null']}}, ['task_id', 'expected_version', 'lease_id']),
    'change_task_status': write({**CHANGE, 'target_status': {'type': 'string', 'enum': ['in_progress']}}, ['task_id', 'expected_version', 'lease_id', 'target_status']),
    'get_file_text': schema({'file_id': TASK_ID, 'cursor': STRING, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50000}}, ['file_id']),
    'prepare_upload': write({**LEASE, 'filename': {'type': 'string', 'minLength': 1, 'maxLength': 255}, 'size': {'type': 'integer', 'minimum': 1}, 'sha256': {'type': 'string', 'pattern': '^[0-9a-fA-F]{64}$'}, 'content_type': STRING}, ['task_id', 'lease_id', 'filename', 'size', 'sha256', 'content_type']),
    'complete_upload': write({'upload_id': TASK_ID, 'lease_id': TASK_ID}, ['upload_id', 'lease_id']),
    'submit_result': write(DELIVERY_FIELDS, ['task_id', 'expected_version', 'lease_id', 'summary']),
    'claim_task_direct': write({**TASK, 'expected_version': VERSION}, ['task_id', 'expected_version']),
    'submit_results_batch': write({'items': {'type':'array', 'minItems':1, 'maxItems':20,
        'items':schema({**DELIVERY_FIELDS, 'summary':{'type':'string','minLength':1,'maxLength':20000},
                        'file_ids':{'type':'array','maxItems':20,'items':TASK_ID,'uniqueItems':True}},
                       ['task_id','expected_version','summary','test_evidence','delivery_review'])}}, ['items']),
}

TOOL_DESCRIPTIONS = {
    'claim_task_direct': '仅供本人明确委托 AI 在当前对话内处理的普通任务。此操作不会新开会话。本人自行领取或提交用 tasks.claim_start 或 tasks.submit_own。已允许 AI 执行后按最新版本领取 15 分钟租约，无需 start_here。不要用于接力或交接。',
    'submit_results_batch': '只批量送验已授权 AI 执行并完成的成果，每批最多 20 项，无需逐项确认。逐项核实成果、验证证据和审校记录。无租约时按版本直接领取并送验，已有租约必须传自己的 lease_id。附件先领取并用 review_delivery 审校。逐项核对 items 回执，成功仅到待验收。',
    'review_delivery': '送验前按当前租约检查说明和本人获权的产出附件。仅返回需核对的位置和原因，不改写、不送验。核实提示后再单项或批量送验。',
    'device_heartbeat': '仅客户端自动登记设备及上报心跳，不能由对话伪造设备或开启执行。',
    'list_devices': '查询本人设备在线、启停及定向请求状态。不返回凭证密钥。',
    'request_run': '用户明确要求 AI 通过订阅执行、按顺序执行或新开项目会话时，优先交给本人的在线订阅。用 get_workbench 的 dispatch_device_ids 和 list_devices 核对设备与任务版本，按指定顺序逐项派发。pending 表示排队，Codex 订阅扫描并成功领取后才会启动项目会话。不要再调用 claim_task_direct。',
    'cancel_run': '取消本人尚未领取的定向请求，允许恢复自动扫描。',
    'report_preflight': '指定执行器回报预检原因。临时失败可传 retryable=true，在原请求有效期内由原设备重试。不要发送密钥和本机路径。',
    'get_node_activity': '只读当前项目中获准的步骤、会话别名、交付版本和下游。run_id、node_id 分别取自 get_team_flow 的 nodes[].run_id 与 nodes[].id。',
    'get_team_flow': '只读项目工位与任务交接，需要 tasks:manage 和 tasks:read。仅授权项目与类型，不能据此判断出勤。普通插件使用 get_workbench。',
    'get_workbench': '打开个人交互工作台，含今日任务、提醒、交接、材料、活动和集成入口，按权限显示。execute 我执行、created 我创建、review 我验收（phase=completed 查已验收）。execute 首页 relay_receipts 可查本设备最近接力和验收状态，按 q 查编号。默认 5 条，需更多时传 next_cursor 作为 cursor。没有卡片时按编号、任务、状态和下一步直接回答。',
    'get_task_form_options': '查询可选客户、团队、成员与授权任务类型。仅限当前凭证授权项目。',
    'get_codex_relay': '仅本机 Codex。读取单任务接力状态。等待本人确认时以 wait_seconds=20 持续查询 pending，直到 authorized 或关闭。不要结束对话等待下一条消息。送验后查 submitted、task_status 和 handoffs_completed，无需再次读取任务正文。',
    'claim_codex_relay': '仅已获本人限时授权的 Codex。核对本机项目、干净分支、已同步 HEAD、本会话 CODEX_THREAD_ID。初次须 authorized，后继须 launching 并带对应 handoff_id。仅从本次回执取租约，切勿转发。',
    'reserve_codex_successor': '仅原会话停机后用原租约号申请启动一次。仅当 launch=true 才在同一本机项目用宿主 create_thread 新开一次会话。不得重复启动或转交租约。',
    'get_task_confirmation': '读取本连接发起的本人确认回执。pending 仍未授权，confirmed 才代表已确认；此工具从不执行操作。',
    'apply_task_decision': '仅在用户明确指定任务和操作时直接验收 accept 或确认 AI 执行 authorize。优先于确认链接，无需再次点击或输入。先查工作台最新版本，验收传 delivery_id，AI 说明可省略。批量逐条执行并跳过排除项。仅报告成功回执，不自动领取任务。',
    'create_task_intent': 'Codex 明确要求无人值守时选 authorize_relay，附已核对的 workspace，展示链接后立即循环 get_codex_relay 等待授权。生成十分钟有效的本人确认链接，不执行操作。接力用 resume_here 和 handoff 对象，须先核对 get_handoff、当前项目、干净工作区和已同步提交。明确要在此对话执行且已委托时用 claim_task_direct。在此对话执行但未委托时用 start_here，登录确认后用 get_task 获取本凭证的 15 分钟租约。验收、退回、已验收退回必须给出最新 delivery_id，历史已验收任务确无交付时留空。请用户自行登录确认。',
    'list_tasks': '需要tasks:manage；按当前成员真实可见权限及Key项目/类型范围列任务，含未确认草稿。自动开发扫描仍用list_my_tasks。',
    'publish_task': '本人明确要求发布且具有发布权限时调用。需 Codex 直接发布和修改授权或 tasks:manage；发布草稿但不确认AI执行。',
    'edit_task': '本人明确要求修改且具有编辑权限时调用。需 Codex 直接发布和修改授权或 tasks:manage；复用平台字段、版本和状态规则。范围改变会撤销AI确认及旧租约。',
    'start_task': '需要tasks:manage且本人当前具有开始权限；只标记任务开始，不授予AI编码授权或租约。',
    'complete_task': '需要tasks:manage且本人当前具有验收权限；针对最新delivery_id确认完成，不允许执行成员绕过验收权限。自动订阅不调用此工具。',
    'list_projects': '列出当前 Agent 获授权的项目。',
    'list_my_tasks': '仅读取代表成员本人执行或共同执行、并经人员确认AI自主完成的任务；管理员同样限制。支持状态、项目、更新时间与游标分页。',
    'get_task': '读取任务标准、当前版本、计划、授权附件与可用操作。',
    'list_task_events': '读取授权任务的事件增量。',
    'create_task': '新增未确认的任务草稿；不会发布、通知或自动授权AI执行，人员确认前不进入订阅。',
    'draft_tasks': '原子创建多张任务草稿，按 client_item_id 返回稳定映射。',
    'update_task': '仅维护授权允许的非执行范围字段；不能改写人工确认的任务目标或说明，需由人员编辑后重新确认。',
    'recommend_assignees': '按项目权限、技能和负载推荐责任人，不自动派发。',
    'claim_task': '领取代表成员本人主执行或共同执行的任务，获得有时效执行租约；同一任务仅一份有效租约，不改变现有主执行人，不开放公共待认领池。',
    'renew_claim': '延长自己持有的执行租约。',
    'release_claim': '释放自己的执行租约，不回滚任务状态。',
    'update_progress': '回填进度及阻塞原因，不改变主状态。',
    'change_task_status': '将待开始任务标记进行中；领取已自动开始时按当前版本作无副作用确认。送验必须调用 submit_result。',
    'get_file_text': '读取授权文件解析文本与证据；原件默认不向成员开放。',
    'prepare_upload': '为产出申请受控 HTTP 上传地址；需另用 Bearer 认证上传文件。',
    'complete_upload': '校验上传内容并登记文件，返回可供送验使用的 file_id。',
    'submit_result': '送验前检查文风、事实及验证范围，用 delivery_review 记录实际审校情况。保存新的交付版本和证据并送验；只进入待验收，不自行验收。',
}

# 仅选择已经登记的动作。ids 只接受该动作列出的标识，不接收任意路径或请求头。
PLATFORM_SCOPE = 'platform:account'
_PLAT_NAME = {'type': 'string', 'pattern': r'^[a-z0-9_]+\.[a-z0-9_]+$', 'maxLength': 100}
_PLAT_PARAMS = {
    'action': _PLAT_NAME,
    'ids': {'type': 'object', 'additionalProperties': {'type': 'string', 'minLength': 1, 'maxLength': 512}},
    'query': {'type': 'object', 'additionalProperties': {'type': ['string', 'integer', 'boolean']}},
    'language': {'enum': ['zh-CN', 'en-US']},
}
_PLAT_FILE = schema({'name': REQUEST, 'content_type': REQUEST,
                     'base64': {'type': 'string', 'minLength': 1}}, ['name', 'base64'])
_PLAT_OFFSET = {'type': 'integer', 'minimum': 0}
PLATFORM_SCHEMAS = {
    'platform_catalog': schema({'page': REQUEST, 'module': REQUEST, 'keyword': REQUEST, 'action': _PLAT_NAME,
                                'offset': _PLAT_OFFSET, 'limit': PAGE['limit']}),
    'platform_query': schema({**_PLAT_PARAMS, 'offset': _PLAT_OFFSET, 'limit': PAGE['limit'],
                              'byte_offset': _PLAT_OFFSET}, ['action']),
    'platform_execute': write({**_PLAT_PARAMS, 'body': {'type': 'object'}, 'file': _PLAT_FILE,
                               'private_fields': {'type': 'array', 'items': REQUEST, 'uniqueItems': True}},
                              ['action']),
    'platform_receipt': schema({'request_id': REQUEST}, ['request_id']),
}
TOOL_SCHEMAS.update(PLATFORM_SCHEMAS)
TOOL_SCHEMAS.update(opc_contract.SCHEMAS)
TOOL_DESCRIPTIONS.update(opc_contract.DESCRIPTIONS)
TOOL_DESCRIPTIONS.update({
    'platform_catalog': '按本人实时权限发现平台功能。按网页路径 page、模块 module 或关键词 keyword 查操作，传 action 看 ids、query、body 和本人确认要求。',
    'platform_query': '查询本人有权访问的业务记录。先用 platform_catalog 查 action。列表支持 offset、limit，文件按 byte_offset 分块返回。',
    'platform_execute': '执行已明确委托的平台动作。先按目录核对 action、对象和版本，用唯一 request_id。密码和验证码由本人在安全页填写，勿写入参数。pending 仅代表待确认。',
    'platform_receipt': '按本连接的 request_id 查看操作状态。回执不包含密钥或业务正文。',
})
