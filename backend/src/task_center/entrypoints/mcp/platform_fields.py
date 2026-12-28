"""用原有 FastAPI / Pydantic 契约描述参数，只为未声明字段的字典补充表单。"""
from functools import lru_cache

from task_center.core.errors import AppError

_PERSON = 'name username gender role active skills available responsibilities'
_PROJECT = 'name description git_url manager_ids mail_account_id status'
_TASK = ('title type priority project_id owner_team_id customer_id assignee_id acceptor_id owner_ids collaborator_ids '
         'description acceptance_criteria deliverable execution_mode start_date due_date test_date review_date '
         'release_date require_file fields milestone_id recommendation_id source_file_ids template_file_ids dependency_ids')
_REPORT = 'team_id report_type user_id date cadence recipients'
_SUBSCRIPTION = 'team_id self_service report_type cadence weekday month_day time enabled recipients subject_user_ids'
_MAIL = ('email name smtp_host smtp_port security auth_type secret_env secret_file oauth_token_url oauth_client_id '
         'oauth_client_secret_env team_ids')
_DEPLOYMENT = ('project_customer_id project_id customer_id name environment status implementation_owner_ids deployer_ids '
               'server_ip server_username database_address database_username database_schema deploy_directory '
               'backup_instructions startup_instructions restart_instructions update_instructions build_instructions notes')
_REVIEW = 'reason delivery_id delivery_version'
_TASK_ACTION = {
    'set_owners': 'owner_ids', 'set_ai_execution': 'ai_execution_confirmed ai_instructions',
    'set_execution_mode': 'execution_mode', 'pause': 'reason', 'cancel': 'reason',
    'resume': 'start_date due_date', 'progress': 'progress blocked_reason blocked_until note',
    'reassign': 'assignee_id collaborator_ids reason',
    'reschedule': 'start_date due_date test_date review_date release_date reason',
    'submit': 'summary file_ids links test_evidence', 'accept': _REVIEW, 'reject': _REVIEW,
    'return_accepted': _REVIEW, 'record_test': 'actual_test_at note', 'release': 'actual_release_at note',
}
_FIELDS = {
    'account.gender': 'gender', 'account.language': 'locale', 'account.email_request': 'email', 'users.initial_email': 'email',
    'users.create': _PERSON + ' email must_change_password', 'users.update': _PERSON + ' email',
    'teams.create': 'name manager_id', 'teams.update': 'name default_mail_account_id',
    'teams.replace_members': 'expected_members members', 'teams.add_member': 'user_id role',
    'projects.create': _PROJECT + ' team_ids', 'projects.update': _PROJECT,
    'projects.replace_members': 'expected_members members', 'projects.add_member': 'user_id role',
    'projects.authorize_team': 'team_id', 'customers.create': 'name description',
    'customers.update': 'name description', 'customers.link': 'customer_id git_branch', 'git.branch': 'git_branch',
    'workspaces.save': 'project_id customer_id local_directory', 'workspaces.batch': 'items',
    'leave.create': 'user_id kind start_date end_date reason', 'leave.update': 'expected_version kind start_date end_date reason',
    'templates.create': 'name type fields', 'templates.update': 'name fields',
    'milestones.create': 'project_id name due_date', 'tasks.create': _TASK + ' related_task_id',
    'tasks.update': _TASK + ' expected_version progress blocked_reason blocked_until',
    'tasks.batch_drafts': 'action tasks', 'tasks.batch_publish': 'tasks',
    'tasks.dispatch_test': 'expected_version assignee_id due_date',
    'tasks.dispatch_development': 'expected_version assignee_id due_date',
    'tasks.dispatch_operations': 'expected_version assignee_id due_date test_passed',
    'tasks.recommend': 'project_id owner_team_id skills due_date',
    'files.update': 'task_id shared sensitive', 'reports.generate_weekly': 'team_id week_start recipients',
    'reports.generate_personal': 'user_id team_id week_start recipients',
    'reports.generate_daily': _REPORT, 'reports.save_daily': _REPORT, 'reports.generate_stage': _REPORT,
    'reports.save_stage': _REPORT, 'exports.create': 'format filters',
    'subscriptions.create_report': _SUBSCRIPTION, 'subscriptions.update_report': _SUBSCRIPTION,
    'mail.create': _MAIL, 'mail.update': _MAIL + ' status project_id set_default_team_id', 'mail.resolve': 'sent',
    'models.test': 'provider model',
    'models.update': 'providers default_provider default_model allowed_hosts timeout_seconds max_concurrency sensitive_grants allow_sensitive',
    'assistant.create': 'title project_id customer_id owner_team_id provider model',
    'assistant.context': 'project_id customer_id owner_team_id', 'assistant.send': 'content file_ids provider model request_id',
    'assistant.retry': 'provider model', 'assistant.edit_draft': 'patch expected_version',
    'assistant.confirm_drafts': 'draft_ids versions', 'assistant.publish': 'task_ids versions',
    'operations.retention': 'audit_retention_days file_retention_days', 'operations.cleanup': 'preview_id',
    'credentials.issue': 'name user_id project_ids scopes task_types source_file_ids expires_in_days permanent account_access',
    'credentials.scopes': 'scopes expected_scopes', 'credentials.rotate': 'expires_in_days permanent',
    'devices.request_run': 'device_id expected_version request_id', 'dashboard.analysis': 'project_id customer_id',
    'deployments.create': _DEPLOYMENT, 'deployments.update': _DEPLOYMENT + ' expected_version',
    'deployments.add_component': _DEPLOYMENT, 'deployments.reveal': 'kind',
}
PRIVATE = {
    'account.password': ['current_password', 'new_password'],
    'account.email_confirm': ['token'], 'account.verify_confirm': ['token'], 'users.create': ['password'], 'users.update': ['password'],
    'mail.create': ['secret'], 'mail.update': ['secret'],
    **{name: ['server_password','database_password'] for name in
       ('deployments.create','deployments.update','deployments.add_component')},
}
TASK_DATES = ['due_date','created_at','updated_at','latest_delivery_at','completed_at']
PERSONAL_REQUEST_ACTIONS = frozenset(('tasks.claim_start','tasks.submit_own','tasks.record_completed',
                                     'tasks.add_todo','projects.first'))

TASK_VIEWS = {
    'mine_view':['pending','all','completed','claimable'],
    'quick':['all','execution','review','todo','in_progress','overdue','blocked','ai_unconfirmed','unassigned'],
    'sort_by':['risk','start_date','test_date','review_date','release_date',*TASK_DATES],
    'direction':['asc','desc'], 'date_field':TASK_DATES, 'period':['today','week','month']
}
TASK_FILTERS = ('mine mine_history project_id team_id customer_id assignee_id status type q task_scope updated_since '
                'date_field start end include_published').split()


_REQUIRED = {
    'tasks.dispatch_operations':'test_passed',
    'account.gender':'gender', 'users.create':'name', 'teams.create':'name', 'projects.create':'name',
    'teams.replace_members':'expected_members members', 'projects.replace_members':'expected_members members',
    'teams.add_member':'user_id', 'projects.add_member':'user_id', 'projects.authorize_team':'team_id',
    'leave.create':'start_date end_date', 'templates.create':'name type', 'milestones.create':'project_id name',
    'tasks.create':'project_id owner_team_id title', 'tasks.set_execution_mode':'execution_mode',
    'tasks.set_ai_execution':'ai_execution_confirmed', 'tasks.set_owners':'owner_ids',
    'tasks.submit':'summary', 'tasks.reject':'reason', 'tasks.cancel':'reason', 'tasks.return_accepted':'reason',
    'tasks.record_test':'note', 'tasks.reassign':'assignee_id reason', 'tasks.reschedule':'reason',
    'tasks.batch_drafts':'action tasks', 'tasks.batch_publish':'tasks', 'workspaces.batch':'items',
}


def _form_schema(action):
    from task_center.deployments import ENVIRONMENTS, STATUSES
    from task_center.services import PRIORITIES
    from task_center.task_types import TASK_TYPES

    fields = _FIELDS.get(action.name, 'expected_version ' + _TASK_ACTION.get(action.selector,''))
    props = {key:_property(key) for key in fields.split()}
    required = _REQUIRED.get(action.name, '').split()
    if 'expected_version' in props:
        required.insert(0, 'expected_version')
    if action.name.startswith('deployments.'):
        choices = {'status':sorted(STATUSES), 'environment':sorted(ENVIRONMENTS)}
    else:
        choices = {'execution_mode':['standard','remote'], 'priority':sorted(PRIORITIES),
                   'type':list(TASK_TYPES), 'role':['member','manager']}
        if action.name.startswith('users.'):
            choices['role'].extend(['admin','viewer'])
    if action.name == 'tasks.batch_drafts':
        choices['action'] = ['discard', 'restore']
    if action.name.startswith('leave.'):
        choices['kind'] = ['leave', 'vacation']
    for key in props.keys() & choices.keys():
        props[key]['enum'] = choices[key]
    body = {'type':'object', 'properties':props}
    if required:
        body['required'] = required
    if action.name=='users.create':
        body['anyOf']=[{'required':['username']},{'required':['email']}]
    return body


def _property(key):
    if key == 'gender':
        return {'enum':['male', 'female', None]}
    if key in ('members', 'expected_members'):
        return {'type':'array', 'items':{'type':'object', 'properties':{
            'user_id':{'type':'string'}, 'role':{'enum':['member','manager']}}, 'required':['user_id','role']}}
    if key == 'tasks':
        return {'type':'array', 'minItems':1, 'maxItems':100, 'items':{'type':'object',
                'properties':{'id':{'type':'string'}, 'expected_version':{'type':'integer','minimum':1}},
                'required':['id','expected_version']}}
    if key == 'links':
        return {'type':'array','maxItems':100,'items':{'anyOf':[{'type':'string','format':'uri'},
                {'type':'object','properties':{'url':{'type':'string','format':'uri'}},'required':['url']}]}}
    if key.endswith('_ids') or key in ('skills','recipients','scopes','expected_scopes','allowed_hosts','task_types'):
        return {'type':'array','items':{'type':'string'}}
    if key in ('drafts','items','providers','sensitive_grants'):
        return {'type':'array','items':{'type':'object'}}
    if key in ('expected_version','version','delivery_version','progress','timeout_seconds','max_concurrency','expires_in_days',
               'weekday','month_day','smtp_port','audit_retention_days','file_retention_days'):
        return {'type':'integer'}
    if key in ('require_file','ai_execution_confirmed','test_passed','shared','sensitive','enabled','self_service','active',
               'available','sent','must_change_password','permanent','allow_sensitive','account_access'):
        return {'type':'boolean'}
    if key in ('patch','fields','filters','versions'):
        return {'type':'object'}
    if key.endswith('_date') or key in ('date','week_start'):
        return {'type':'string','format':'date'}
    return {'type':'string'}


@lru_cache(maxsize=400)
def describe(action):
    from task_center.main import app
    spec = app.openapi()
    op = spec['paths'][action.path][action.method.lower()]
    query = {p['name']: dict(p['schema'], required=p.get('required',False))
             for p in op.get('parameters',[]) if p['in']=='query'}
    if action.name in ('tasks.list','tasks.recycle_bin'):
        query.update({key:{} for key in TASK_FILTERS})
        query.update({key:{'enum':values} for key,values in TASK_VIEWS.items()
                      if action.name=='tasks.list' or key not in ('quick','mine_view')})
    if action.name == 'account.oauth':
        query = {key:{'type':'string'} for key in ('response_type','redirect_uri','client_id','resource',
                                                   'code_challenge','code_challenge_method','state','scope')}
    content = op.get('requestBody',{}).get('content',{})
    upload = 'multipart/form-data' in content
    body = next(iter(content.values()),{}).get('schema',{})
    def expand(value):
        if isinstance(value,list):
            return [expand(item) for item in value]
        if not isinstance(value,dict):
            return value
        if '$ref' in value:
            return expand(spec['components']['schemas'][value['$ref'].split('/')[-1]])
        return {k:expand(v) for k,v in value.items()}
    if action.mode=='native':
        body={}
    elif action.route == '/feature-06/{name}':
        from task_center.feature06 import OPERATIONS
        body=OPERATIONS[action.selector][0].model_json_schema()
    elif action.route == '/tasks/{ident}/{action}' or action.name in _FIELDS:
        body = _form_schema(action)
    else:
        body=expand(body)
    if action.name in PERSONAL_REQUEST_ACTIONS:
        # 本人批准后由确认单生成幂等键，兼容已填写内层编号的旧请求。
        body['required']=[key for key in body.get('required',[]) if key!='request_id']
    if action.fixed or upload:
        skip = 'action' if action.fixed else 'file'
        body.get('properties',{}).pop(skip,None)
        body['required']=[k for k in body.get('required',[]) if k!=skip]
    return {'ids':action.ids,'query':query,'body':body,'file':upload,'private_fields':PRIVATE.get(action.name,[])}


def validate(action, args):
    spec=describe(action)
    identifiers=args.get('ids',{})
    if set(identifiers)!=set(action.ids) or any(
            v in ('.','..') or any(c in v for c in '/\\%?#\r\n\0') for v in identifiers.values()):
        raise AppError('VALIDATION_ERROR','请按目录提供对象编号',422)
    query=args.get('query',{})
    if set(query)-set(spec['query']):
        raise AppError('VALIDATION_ERROR','查询参数不属于此操作',422)
    if action.name in ('tasks.list','tasks.recycle_bin'):
        if any(k in query and query[k] not in enum for k,enum in TASK_VIEWS.items()):
            raise AppError('VALIDATION_ERROR','任务筛选值无效',422)
        if 'period' in query and ('start' in query or 'end' in query):
            raise AppError('VALIDATION_ERROR','请选择快捷日期或自定义日期',422)
    body=args.get('body',{})
    extra=set(body)-set(spec['body'].get('properties',{}))
    if extra:
        raise AppError('VALIDATION_ERROR','表单字段不属于此操作，密码和验证码请在本人页面输入',422)
    if set(args.get('private_fields',[]))-set(spec['private_fields']):
        raise AppError('VALIDATION_ERROR','私密字段不属于此操作',422)
    if spec['file'] != ('file' in args):
        raise AppError('VALIDATION_ERROR','请按目录指定文件',422)
