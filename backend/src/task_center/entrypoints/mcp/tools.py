"""Public, intentionally narrow MCP tool contracts."""
from __future__ import annotations
from task_center.task_types import TASK_TYPES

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
                               'reason':{'type':'string','minLength':1,'maxLength':240}},
                              ['task_id','run_request_id','device_key','reason']),
    'get_workbench': schema({**PAGE, 'view': {'type':'string', 'enum':['execute','created','review']},
                             'project_id': TASK_ID, 'customer_id': TASK_ID, 'team_id': TASK_ID,
                             'q': {'type':'string', 'maxLength':200}, 'phase': STRING}),
    'get_task_form_options': schema({'project_id': TASK_ID}, ['project_id']),
    'create_task_intent': write({**TASK, 'expected_version': VERSION, 'delivery_id': {'type':['string','null']},
                                 'action': {'type':'string','enum':['start_here','publish','authorize','revoke','accept','reject','return_accepted']}},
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
    'claim_task': write({**TASK, 'device_key':DEVICE_KEY, 'run_request_id':TASK_ID, 'expected_version': VERSION, 'lease_seconds': LEASE_SECONDS}, ['task_id', 'expected_version']),
    'renew_claim': write({**LEASE, 'lease_version': VERSION, 'lease_seconds': LEASE_SECONDS}, ['task_id', 'lease_id', 'lease_version']),
    'release_claim': write({**LEASE, 'lease_version': VERSION}, ['task_id', 'lease_id', 'lease_version']),
    'update_progress': write({**CHANGE, 'progress': {'type': 'integer', 'minimum': 0, 'maximum': 100}, 'note': STRING, 'blocked_reason': STRING, 'blocked_until': {'type': ['string', 'null']}}, ['task_id', 'expected_version', 'lease_id']),
    'change_task_status': write({**CHANGE, 'target_status': {'type': 'string', 'enum': ['in_progress']}}, ['task_id', 'expected_version', 'lease_id', 'target_status']),
    'log_work': write({**LEASE, 'work_date': {'type': 'string', 'pattern': '^\\d{4}-\\d{2}-\\d{2}$'}, 'minutes': {'type': 'integer', 'minimum': 1, 'maximum': 1440}, 'started_at': STRING, 'ended_at': STRING, 'note': STRING}, ['task_id', 'lease_id', 'work_date']),
    'get_file_text': schema({'file_id': TASK_ID, 'cursor': STRING, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50000}}, ['file_id']),
    'prepare_upload': write({**LEASE, 'filename': {'type': 'string', 'minLength': 1, 'maxLength': 255}, 'size': {'type': 'integer', 'minimum': 1}, 'sha256': {'type': 'string', 'pattern': '^[0-9a-fA-F]{64}$'}, 'content_type': STRING}, ['task_id', 'lease_id', 'filename', 'size', 'sha256', 'content_type']),
    'complete_upload': write({'upload_id': TASK_ID, 'lease_id': TASK_ID}, ['upload_id', 'lease_id']),
    'submit_result': write({**CHANGE, 'summary': {'type': 'string', 'minLength': 1}, 'file_ids': {'type': 'array', 'items': TASK_ID}, 'links': {'type': 'array', 'items': {'type': 'object'}}, 'test_evidence': STRING, 'quality_warnings': {'type':'array','maxItems':10,'items':{'type':'string','minLength':1,'maxLength':150},'description':'本机审校提示，禁止回传材料原文、文件名、设备路径与凭据。'}, 'delivery_review': {'type':'string','minLength':1,'maxLength':500,'description':'记录本轮交付前实际审校的内容、调整和未核实项，不得虚构通过。'}, 'worklog_ids': {'type': 'array', 'items': TASK_ID}}, ['task_id', 'expected_version', 'lease_id', 'summary']),
}

TOOL_DESCRIPTIONS = {
    'review_delivery': '送验前按当前租约检查说明和本人获权的产出附件。仅返回需核对的位置和原因，不改写、不送验。人工核对后才可调用 submit_result。',
    'device_heartbeat': '仅客户端自动登记设备及上报心跳，不能由对话伪造设备或开启执行。',
    'list_devices': '查询本人设备在线、启停及定向请求状态。不返回凭证密钥。',
    'request_run': '对已授权给本人的任务发起指定设备执行，等待本机预检，不能代为领取。',
    'cancel_run': '取消本人尚未领取的定向请求，允许恢复自动扫描。',
    'report_preflight': '指定执行器回报本机预检失败原因，不要发送密钥和本机路径。',
    'get_workbench': '个人任务看板。execute 我执行、created 我创建、review 我验收（phase=completed 查已验收）。返回分组数量、任务版本、allowed_actions 和已授权交付摘要。',
    'get_task_form_options': '查询可选客户、团队、成员与授权任务类型。仅限当前凭证授权项目。',
    'create_task_intent': '生成十分钟有效的本人确认链接，不执行操作。start_here 仅限允许交互执行的工作台，登录确认后用 get_task 获取本凭证的 15 分钟租约。验收、退回、已验收退回必须给出最新 delivery_id，历史已验收任务确无交付时留空。请用户自行登录确认。',
    'list_tasks': '需要tasks:manage；按当前成员真实可见权限及Key项目/类型范围列任务，含未确认草稿。自动开发扫描仍用list_my_tasks。',
    'publish_task': '需要tasks:manage且本人当前具有发布权限；发布草稿但不确认AI执行。',
    'edit_task': '需要tasks:manage且本人当前具有编辑权限；复用平台字段、版本和状态规则。范围改变会撤销AI确认及旧租约。',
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
    'log_work': '登记代表成员实际工时。提供带时区的started_at与ended_at时服务端计算分钟并按成员合并重叠区间；无区间须提供minutes，保留为无法精确去重的时长。重复请求幂等。',
    'get_file_text': '读取授权文件解析文本与证据；原件默认不向成员开放。',
    'prepare_upload': '为产出申请受控 HTTP 上传地址；需另用 Bearer 认证上传文件。',
    'complete_upload': '校验上传内容并登记文件，返回可供送验使用的 file_id。',
    'submit_result': '送验前检查文风、事实及验证范围，用 delivery_review 记录实际审校情况。保存新的交付版本和证据并送验；只进入待验收，不自行验收。',
}
