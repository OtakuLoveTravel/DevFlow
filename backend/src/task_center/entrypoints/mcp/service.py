"""Agent authorization, durable replay and atomic execution leases.

All task rules go through TaskService; this module adds agent-specific constraints.
"""
from __future__ import annotations

import base64
import hashlib
from importlib import import_module
from threading import RLock
import json
import secrets
from datetime import datetime, timedelta, timezone

from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import object_session

from task_center.core import database
from task_center import devices, handoff, codex_relay
from task_center.workspace import busy_code_tasks
from task_center.core.errors import AppError
from task_center.core.security import Principal
from task_center.opc.scope import check_batch_scope, personal_project
from task_center.opc import contract as opc_contract
from task_center.models import AuditEvent, File, Milestone, PlanVersion, Project, ProjectMember, ProjectTeam, Task, TaskCollaborator, TaskEvent, TaskFile, Team, User, Customer, ProjectCustomer
from task_center.services import TYPES, TaskService, serialize, agent_executable, ai_execution_ready
from .models import AgentCredential, AgentUpload, IdempotencyRecord, TaskLease, new_id, now
from .tools import TOOL_SCHEMAS, TOOL_DESCRIPTIONS, PLATFORM_SCOPE, PLATFORM_SCHEMAS

INTERACTIVE_BLOCKED = {'receive_handoff', 'claim_task', 'update_task', 'change_task_status', 'report_preflight'}
DIRECT_DELIVERY = {'claim_task_direct', 'submit_results_batch'}
WORKSPACE_READ = 'workspace:read'
CODEX_OPTIONAL_SCOPES = {'workbench:claim', 'workbench:decide', 'workbench:author',
                         'tasks:create', 'tasks:dispatch', WORKSPACE_READ}
WORKSPACE_FLOW = {'get_team_flow', 'get_node_activity', 'list_flow_events'}
SCOPES = {WORKSPACE_READ, 'workbench:read', 'tasks:dispatch', 'tasks:read', 'tasks:create', 'tasks:claim', 'tasks:write', 'tasks:manage', 'files:read', 'files:write', 'results:submit', 'recommendations:read'}
MEMBER_TOOLS = {'publish_task':'publish','edit_task':'edit','start_task':'start','complete_task':'accept'}
DEVICE_TOOLS = {'device_heartbeat':'tasks:read', 'list_devices':'tasks:read', 'request_run':'tasks:dispatch',
                'cancel_run':'tasks:dispatch', 'report_preflight':'tasks:claim'}
TOOL_SCOPE = {
    **opc_contract.SCOPES,
    **dict.fromkeys(PLATFORM_SCHEMAS, PLATFORM_SCOPE),
    **DEVICE_TOOLS, **dict.fromkeys(codex_relay.TOOLS,'workbench:execute'),
    **dict.fromkeys(DIRECT_DELIVERY, 'workbench:claim'),
    'apply_task_decision':'workbench:decide',
    'review_delivery':'workbench:execute',
    'get_team_flow': 'tasks:manage',
    'get_node_activity':'tasks:manage',
    'get_workbench':'workbench:read', 'get_task_form_options':'workbench:read', 'create_task_intent':'workbench:read','get_task_confirmation':'workbench:read',
    'list_projects': 'tasks:read', 'list_my_tasks': 'tasks:read', 'get_task': 'tasks:read',
    'list_task_events': 'tasks:read', 'create_task': 'tasks:create', 'draft_tasks': 'tasks:create',
    'update_task': 'tasks:write', 'recommend_assignees': 'recommendations:read',
    'claim_task': 'tasks:claim', 'renew_claim': 'tasks:claim', 'release_claim': 'tasks:claim',
    'update_progress': 'tasks:write', 'change_task_status': 'tasks:write',
    'get_file_text': 'files:read', 'prepare_upload': 'files:write', 'complete_upload': 'files:write',
    'submit_result': 'results:submit',
    'list_tasks':'tasks:manage', 'publish_task':'tasks:manage', 'edit_task':'tasks:manage', 'start_task':'tasks:manage', 'complete_task':'tasks:manage',
}
WRITE_TOOLS = {'apply_task_decision', 'create_task_intent', 'create_task', 'draft_tasks', 'update_task', 'claim_task', 'renew_claim', 'release_claim', 'update_progress', 'change_task_status', 'prepare_upload', 'complete_upload', 'submit_result'}
WRITE_TOOLS.add('platform_execute')
WRITE_TOOLS.update(opc_contract.WRITES)
WRITE_TOOLS.update(codex_relay.TOOLS - {'get_codex_relay'})
WRITE_TOOLS.update(MEMBER_TOOLS)
WRITE_TOOLS.update(DIRECT_DELIVERY)
WRITE_TOOLS.update(set(DEVICE_TOOLS) - {'list_devices'})


EXTENSIONS = {}
_registry_lock = RLock()
_loaded = False


def load_extensions():
    """只从仓库固定模块加载，拒绝覆盖内建工具或不完整的授权声明。"""
    global _loaded
    with _registry_lock:
        if _loaded:
            return
        pending = {}
        for index in range(1, 10):
            path = f'task_center.feature{index:02d}'
            module = import_module(path)
            schemas = module.MCP_SCHEMAS
            if not (schemas.keys() == module.MCP_DESCRIPTIONS.keys() == module.MCP_SCOPES.keys()
                    and set(module.MCP_WRITES) <= schemas.keys() and callable(module.execute)):
                raise ValueError(f'{path} 的 MCP 声明不完整')
            for name, definition in schemas.items():
                if name in TOOL_SCHEMAS or name in pending:
                    raise ValueError(f'重复 MCP 工具 {name}')
                if module.MCP_SCOPES[name] not in SCOPES | {'workbench:execute'}:
                    raise ValueError(f'未知 MCP 权限 {name}')
                definition = {**definition, 'additionalProperties': False}
                if name in module.MCP_WRITES:
                    definition['properties'] = {**definition['properties'], 'request_id': {
                        'type': 'string', 'minLength': 1, 'maxLength': 128}}
                    definition['required'] = list(dict.fromkeys(['request_id', *definition.get('required', [])]))
                Draft202012Validator.check_schema(definition)
                pending[name] = module, definition
        for name, (module, definition) in pending.items():
            TOOL_SCHEMAS[name] = definition
            TOOL_DESCRIPTIONS[name] = module.MCP_DESCRIPTIONS[name]
            TOOL_SCOPE[name] = module.MCP_SCOPES[name]
            EXTENSIONS[name] = module
            if name in module.MCP_WRITES:
                WRITE_TOOLS.add(name)
        _loaded = True


AUTHOR_TOOLS = {'publish_task', 'edit_task'}


def _codex_pair(key):
    return key.id.startswith('pair_') and key.created_by == key.user_id and codex_relay.paired(key)


def _author(key):
    return 'workbench:author' in key.scopes and _codex_pair(key)


def _author_read(db, key, actor, task_id):
    if not _author(key):
        return False
    task = db.get(Task, task_id)
    return bool(task and task.project_id in actor.project_ids and
                TaskService(db, actor, member_operations='author').manages(task))


def account_grant(credential):
    return (PLATFORM_SCOPE in credential.scopes and credential.all_projects
            and credential.user_id == credential.created_by and not credential.id.startswith('oauth_')
            and not credential.task_types and not credential.source_file_ids)


def tool_visible(name, credential):
    scopes = credential.scopes
    if name in opc_contract.SCOPES or credential.id.startswith('opc-'):
        return opc_contract.allowed(credential, name)
    if name == 'get_task_confirmation' and credential.id.startswith('oauth_'):
        return False
    if name in PLATFORM_SCHEMAS:
        return account_grant(credential)
    if name in DIRECT_DELIVERY:
        return _codex_pair(credential) and 'workbench:claim' in scopes
    if name in AUTHOR_TOOLS and _author(credential):
        return True
    if name == 'apply_task_decision':
        return _codex_pair(credential) and 'workbench:decide' in scopes
    if name in ('preview_selected_task_drafts','create_batch_publish_intent'):
        from task_center.feature08 import grants
        return not credential.id.startswith('oauth_') and grants(credential)
    if name in WORKSPACE_FLOW:
        return 'tasks:read' in scopes and has_tool_scope(credential, name)
    if name in codex_relay.TOOLS:
        return codex_relay.paired(credential)
    if name in EXTENSIONS:
        # 旧 OAuth 同意页未列出扩展授权，发现、直调和重放均保留原边界。
        if credential.id.startswith('oauth_'):
            return False
        if name == 'capture_work' and 'workbench:read' not in scopes:
            return False
        if (TOOL_SCOPE[name] in {'tasks:manage', WORKSPACE_READ} or EXTENSIONS[name].__name__ == 'task_center.feature04'
                or name == 'save_knowledge_draft') and 'tasks:read' not in scopes:
            return False
        if (credential.name.startswith('DevFlow · ') and name in WRITE_TOOLS
                and TOOL_SCOPE[name] == 'tasks:create' and name != 'create_material_drafts'):
            return False
    if name in EXTENSIONS and name in WRITE_TOOLS and TOOL_SCOPE[name].endswith(':read'):
        if 'tasks:write' not in scopes:
            return False
    if name == 'receive_handoff' and not devices.EXECUTE.issubset(scopes):
        return False
    return (TOOL_SCOPE[name] in scopes
            and (name not in ('get_team_flow','get_node_activity') or 'tasks:read' in scopes)
            and not ('workbench:execute' in scopes and name in INTERACTIVE_BLOCKED))


def utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timezone required')
    return parsed.astimezone(timezone.utc)


def credential_expired(credential):
    """仅独立凭证允许NULL永久，执行租约/上传到期不使用此语义。"""
    if credential.expires_at is None:return False
    try:return utc(credential.expires_at)<=datetime.now(timezone.utc)
    except (ValueError,TypeError,AttributeError):return True


def credential_expiry(data, previous=None):
    """创建默认7天；轮换不指定模式保留原截止时间，不静默延长。"""
    if 'permanent' in data and not isinstance(data['permanent'],bool):
        raise AppError('VALIDATION_ERROR','permanent 必须为布尔值')
    if data.get('permanent'):
        if 'expires_in_days' in data:raise AppError('VALIDATION_ERROR','永久凭证不能同时指定有效天数')
        return None
    if previous is not None and 'permanent' not in data and 'expires_in_days' not in data:
        return previous.expires_at
    days=data.get('expires_in_days',7)
    if not isinstance(days,int) or isinstance(days,bool) or not 1<=days<=90:
        raise AppError('VALIDATION_ERROR','有效期必须为 1–90 天')
    return (datetime.now(timezone.utc)+timedelta(days=days)).isoformat()


def _credential_projects(db, credential, user):
    """始终按代表人和发行人的现有授权取交集，永久不等于永远有权。"""
    if credential.all_projects:
        if user.must_change_password or user.role == 'viewer':
            return set()
        if credential.id.startswith('pair_') and (credential.created_by != user.id or not user.active):
            return set()
        issuer = db.get(User, credential.created_by)
        if not issuer or issuer.must_change_password or (issuer.id != user.id and issuer.role != 'admin'):
            return set()
        if user.role == 'admin':
            return set(db.scalars(select(Project.id)))
        return set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)))
    projects={p for p in credential.project_ids if not personal_project(p)}
    if user.role not in ('admin','organization_admin'):
        projects &= set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==user.id)))
    issuer=db.get(User,credential.created_by)
    # 用户的 active 只控制网页登录。独立凭证仍受当前身份、项目授权和吊销状态约束。
    if not issuer or issuer.must_change_password:
        return set()
    if issuer.role=='admin':return projects
    if issuer.id!=user.id:return set()
    return projects & set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==issuer.id)))


def validate_request_id(request_id: str) -> str:
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
        raise AppError('VALIDATION_ERROR', 'request_id 必须为 1–128 字符的唯一编号')
    return request_id


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def authenticate(db, token: str, *, mcp=False) -> tuple[AgentCredential, Principal]:
    if not token:
        raise AppError('UNAUTHENTICATED', '需要独立 Agent Bearer 凭证', 401)
    credential = db.scalar(select(AgentCredential).where(AgentCredential.token_hash == token_digest(token)))
    if not credential or not credential.active:
        raise AppError('UNAUTHENTICATED', 'Agent 凭证无效或已吊销', 401)
    if credential_expired(credential):
        raise AppError('CREDENTIAL_EXPIRED', 'Agent 凭证已过期', 401)
    user = db.get(User, credential.user_id)
    if not user:
        raise AppError('UNAUTHENTICATED', '代表成员不存在', 401)
    if (credential.id.startswith('pair_') or {'workbench:execute', WORKSPACE_READ, PLATFORM_SCOPE}.intersection(credential.scopes)) and not user.active:
        raise AppError('UNAUTHENTICATED', '交互插件需要有效的成员账号', 401)
    if credential.id.startswith('oauth_'):
        from task_center.agent_oauth import validate_grant
        if not mcp or not user.active:
            raise AppError('UNAUTHENTICATED', 'OAuth 令牌仅限本人授权的 MCP 服务', 401)
        validate_grant(db, credential)
    if user.role == 'viewer' and not (mcp and account_grant(credential) and credential.scopes == [PLATFORM_SCOPE]):
        raise AppError('FORBIDDEN', '只读成员不能使用任务执行代理凭证', 403)
    if user.must_change_password:raise AppError('PASSWORD_CHANGE_REQUIRED','请先登录网页修改初始密码',428)
    live_projects = _credential_projects(db,credential,user)
    if credential.all_projects:
        # 下游同时检查凭证与本人范围。只更新本次读取视图，不写回签发快照。
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(credential, 'project_ids', sorted(live_projects))
    actor = Principal(id=user.id, role=user.role, name=user.name, agent_id=credential.id, scopes=list(credential.scopes), project_ids=list(live_projects))
    return credential, actor


def file_contexts(db, file):
    """Direct and immutable linked task contexts, with no unscoped fallback."""
    ids = set(db.scalars(select(TaskFile.task_id).where(TaskFile.file_id == file.id)))
    if file.task_id:
        ids.add(file.task_id)
    return [task for task in (db.get(Task, ident) for ident in ids) if task is not None]


def task_executor(db, task, user_id):
    return bool(task.assignee_id == user_id or db.scalar(select(TaskCollaborator.id).where(
        TaskCollaborator.task_id == task.id, TaskCollaborator.user_id == user_id)))


def personally_assigned_task(db, actor, task):
    """MCP不继承管理员或项目负责人总览权限，只认本人执行归属。"""
    return bool(task_executor(db, task, actor.id) or
        (task.status == 'draft' and task.created_by == actor.id))


def _visible_file_contexts(db, file, actor, projects, credential=None, require_readable=False, draft_creation=False):
    delegated='tasks:manage' in actor.scopes
    service = TaskService(db, actor, member_operations=delegated)
    visible = []
    for task in file_contexts(db, file):
        if task.project_id not in projects or not service.can_access(task):
            continue
        if actor.agent_id and not delegated and (not personally_assigned_task(db, actor, task) or (not ai_execution_ready(task, actor.id) and not (draft_creation and task.status=='draft' and task.created_by==actor.id))):
            continue
        if credential and credential.task_types and task.type not in credential.task_types:
            continue
        if require_readable:
            explicit = db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == task.project_id, ProjectMember.user_id == actor.id))
            if actor.role == 'admin' and not explicit and (file.sensitive or file.kind == 'source'):
                continue
            if not service.manages(task) and file.kind == 'source':
                link = db.scalar(select(TaskFile).where(TaskFile.task_id == task.id, TaskFile.file_id == file.id))
                shared = (file.task_id == task.id and file.shared) or (link and link.shared)
                if not shared:
                    continue
        visible.append(task)
    return visible


def human_credential_actor(db, actor: Principal, *, allow_viewer=False) -> Principal:
    if actor.agent_id:
        raise AppError('FORBIDDEN', 'Agent 不能管理凭证', 403)
    current=db.get(User,actor.id,populate_existing=True)
    if not current or not current.active:raise AppError('FORBIDDEN','当前成员不存在或已禁用',403)
    if current.role=='viewer' and not allow_viewer:raise AppError('FORBIDDEN','只读成员不能管理代理凭证',403)
    if current.must_change_password:raise AppError('PASSWORD_CHANGE_REQUIRED','请先修改初始密码',428)
    return Principal(id=current.id,role=current.role,name=current.name)


def active_scopes(scopes):
    # 已签发的旧凭证和旧客户端可能还带有该权限。移除它不改变其余授权。
    return list(dict.fromkeys(scope for scope in scopes if scope != 'worklogs:write'))


def issue_credential(db, actor: Principal, data: dict, *, oauth_expiry=None, interactive=False, all_projects=False, workspace_read=False, paired=False) -> dict:
    platform = data.get('account_access') is True
    platform_only = platform and data.get('scopes') == [PLATFORM_SCOPE]
    actor=human_credential_actor(db, actor, allow_viewer=paired and platform_only)
    if platform and (oauth_expiry or actor.id != data.get('user_id') or data.get('project_ids')
                     or data.get('task_types') or data.get('source_file_ids')
                     or not (platform_only or (paired and interactive and all_projects))):
        raise AppError('FORBIDDEN', '平台操作须本人单独授权，不可代签或混用项目限制', 403)
    if actor.role!='admin' and data.get('user_id')!=actor.id:raise AppError('FORBIDDEN','仅可为本人创建Agent凭证',403)
    user = db.get(User, data.get('user_id'))
    if not user:
        raise AppError('VALIDATION_ERROR', '代表成员不存在')
    if user.role=='viewer' and not (paired and platform_only):raise AppError('FORBIDDEN','只读成员不能使用代理凭证',403)
    if not isinstance(data.get('name'), str):
        raise AppError('VALIDATION_ERROR', '请填写凭证名称')
    name = data['name'].strip()
    for key in ('project_ids', 'scopes', 'task_types', 'source_file_ids'):
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            raise AppError('VALIDATION_ERROR', f'{key} 必须为字符串列表')
    projects = list(dict.fromkeys(data.get('project_ids', [])))
    scopes = active_scopes(data.get('scopes', []))
    if all_projects and not platform and (not interactive or projects or user.id != actor.id):
        raise AppError('FORBIDDEN', '全部项目须由本人在插件配对时选择', 403)
    # This capability is a server-issued restriction, never a checkbox on a generic Key.
    allowed_scopes = SCOPES - {WORKSPACE_READ}
    if interactive:
        allowed_scopes = devices.EXECUTE | {'workbench:read', 'workbench:execute', 'tasks:create',
                                             'tasks:dispatch', 'files:read', 'files:write'}
        if actor.id != user.id or not (devices.EXECUTE | {'workbench:read','workbench:execute'}) <= set(scopes):
            raise AppError('FORBIDDEN', '交互执行须本人配对授权', 403)
    if paired and interactive and name == 'DevFlow · codex' and oauth_expiry is None:
        allowed_scopes = allowed_scopes | {'workbench:decide', 'workbench:author', 'workbench:claim'}
    if workspace_read and actor.id == user.id and oauth_expiry is None:
        allowed_scopes = allowed_scopes | {WORKSPACE_READ}
    if platform:
        all_projects = True
        if PLATFORM_SCOPE not in scopes:
            raise AppError('VALIDATION_ERROR','缺少平台操作授权')
        allowed_scopes = allowed_scopes | {PLATFORM_SCOPE}
    if not name or len(name) > 100 or not scopes or not set(scopes) <= allowed_scopes:
        raise AppError('VALIDATION_ERROR', '请填写名称及有效 scope')
    allowed = {p['id'] for p in TaskService(db, actor).get_visible_projects()}
    if not set(projects) <= allowed:
        raise AppError('FORBIDDEN', '不能授予未获授权的项目', 403)
    # The owner must also hold project membership; an administrator may represent
    # itself but cannot turn a normal member into a cross-project administrator.
    memberships = set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)).all())
    if not projects:
        # 普通凭证留空即动态全部。配对和 OAuth 仍按各自的授权流程决定范围。
        standalone = not paired and not interactive and oauth_expiry is None and not workspace_read
        if standalone:
            all_projects = True
        projects = sorted(allowed if user.role in ('admin','organization_admin') else allowed & memberships)
        if not projects and not standalone and not platform:
            raise AppError('FORBIDDEN', '代表成员暂无可授权的项目', 403)
    if user.role not in ('admin', 'organization_admin') and not set(projects) <= memberships:
        raise AppError('FORBIDDEN', '代表成员没有所选项目权限', 403)
    expires_at=credential_expiry(data)
    types = data.get('task_types', [])
    if not isinstance(types, list) or not set(types) <= TYPES:
        raise AppError('VALIDATION_ERROR', '任务类型授权无效')
    source_file_ids = list(dict.fromkeys(data.get('source_file_ids', [])))
    if len(source_file_ids) > 100:
        raise AppError('VALIDATION_ERROR', '来源文件授权不得超过100个')
    for file_id in source_file_ids:
        file = db.get(File, file_id)
        if not file or file.kind != 'source' or not file.ready or not TaskService(db, actor).file_access(file):
            raise AppError('FORBIDDEN', '来源文件不存在或无权授权', 403)
        contexts = file_contexts(db, file)
        if contexts and not _visible_file_contexts(db, file, actor, projects, require_readable=True):
            raise AppError('FORBIDDEN', '来源文件不在可见的授权项目范围', 403)
        if not contexts and actor.role != 'admin':
            raise AppError('FORBIDDEN', '未关联来源仅组织管理员可显式授权', 403)
    if oauth_expiry is not None:
        expires_at = oauth_expiry
    token = ('tc_oauth_' if oauth_expiry else 'tc_agent_') + secrets.token_urlsafe(36)
    credential = AgentCredential(all_projects=all_projects, id=('oauth_' if oauth_expiry else 'pair_' if paired else '') + new_id(), name=name, user_id=user.id, token_hash=token_digest(token), project_ids=projects, scopes=scopes, task_types=types, source_file_ids=source_file_ids, created_by=actor.id, expires_at=expires_at)
    db.add(credential)
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.create', details={'credential_id': credential.id, 'user_id': user.id, 'project_ids': projects, 'all_projects': all_projects, 'scopes': scopes, 'source_file_ids': source_file_ids, 'paired': paired}))
    if oauth_expiry:
        db.flush()  # The code consumption and token mint must commit together.
    else:
        db.commit()
    return {**credential_public(credential), 'token': token}


def credential_public(credential) -> dict:
    public = {key: getattr(credential, key) for key in (
        'id', 'name', 'user_id', 'all_projects', 'task_types', 'active', 'expires_at', 'created_at')}
    files = credential.source_file_ids or []
    db = object_session(credential)
    # 历史快照原样留存，公开清单只返回当前团队范围内的标识。
    visible = set(db.scalars(select(File.id).where(File.id.in_(files)))) if db and files else set()
    return dict(public, project_ids=[p for p in credential.project_ids if not personal_project(p)],
                source_file_ids=[f for f in files if f in visible], scopes=active_scopes(credential.scopes),
                permanent=credential.expires_at is None)


def enable_codex_author(db, actor, credential_id, expected_scopes):
    """本人明确委托已配对的 Codex 直接发布和编辑，保留其他授权。"""
    TaskService(db, actor).write_lock()
    actor = human_credential_actor(db, actor)
    key = db.get(AgentCredential, credential_id, populate_existing=True)
    if not key or key.user_id != actor.id or not _codex_pair(key):
        raise AppError('FORBIDDEN', '仅限本人已配对的 Codex', 403)
    if not key.active or credential_expired(key):
        raise AppError('CREDENTIAL_EXPIRED', '配对已失效', 409)
    if set(active_scopes(expected_scopes)) != set(active_scopes(key.scopes)) or _author(key):
        raise AppError('VERSION_CONFLICT', '权限已改变', 409)
    devices.check_interactive_device(db, key)
    previous = list(key.scopes)
    key.scopes = [*previous, 'workbench:author']
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.scopes', details={
        'credential_id':key.id, 'previous_scopes':previous, 'scopes':key.scopes}))
    db.commit()
    return credential_public(key)


def authorize_all_projects(db, actor, credential_id, expected_projects):
    """将本人自建的独立凭证改为动态范围，不更换令牌或修改操作权限。"""
    TaskService(db, actor).write_lock()
    actor = human_credential_actor(db, actor)
    key = db.get(AgentCredential, credential_id, populate_existing=True)
    if not key or key.user_id != actor.id or key.created_by != actor.id:
        raise AppError('NOT_FOUND', '凭证不存在或无管理权限', 404)
    if key.id.startswith(('pair_', 'oauth_')) or {'workbench:execute', WORKSPACE_READ}.intersection(key.scopes):
        raise AppError('FORBIDDEN', '插件和 OAuth 凭证须重新授权', 403)
    if not key.active or credential_expired(key):
        raise AppError('CREDENTIAL_EXPIRED', '已失效凭证不能调整权限', 409)
    if key.all_projects or set(key.project_ids) != set(expected_projects):
        raise AppError('VERSION_CONFLICT', '授权范围已改变', 409)
    previous = list(key.project_ids)
    key.all_projects = True
    key.project_ids = sorted(_credential_projects(db, key, db.get(User, actor.id)))
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.projects', details={
        'credential_id': key.id, 'previous_project_ids': previous, 'all_projects': True,
        'project_ids': key.project_ids}))
    db.commit()
    return credential_public(key)


def update_credential_scopes(db, actor, credential_id, data):
    TaskService(db,actor).write_lock()
    actor=human_credential_actor(db,actor)
    key=db.get(AgentCredential,credential_id,populate_existing=True)
    if not key or key.id.startswith('opc-') or actor.role!='admin' and key.user_id!=actor.id:
        raise AppError('NOT_FOUND','凭证不存在或无管理权限',404)
    if PLATFORM_SCOPE in key.scopes:
        raise AppError('FORBIDDEN', '平台授权变更须由本人撤销后重新连接', 403)
    interactive = 'workbench:execute' in key.scopes
    if interactive and (key.user_id != actor.id or not _codex_pair(key)):
        raise AppError('FORBIDDEN', '交互插件调整权限须重新配对', 403)
    if key.id.startswith('oauth_'):
        raise AppError('FORBIDDEN','OAuth 凭证调整权限须重新授权',403)
    if not key.active or credential_expired(key):raise AppError('CREDENTIAL_EXPIRED','已失效凭证不能调整权限',409)
    if set(data)!={'scopes','expected_scopes'}:raise AppError('VALIDATION_ERROR','仅允许调整scope并提供原scope')
    for name in ['scopes','expected_scopes']:
        if not isinstance(data[name],list) or any(not isinstance(s,str) for s in data[name]):raise AppError('VALIDATION_ERROR','scope须为字符串列表')
    previous = active_scopes(key.scopes)
    data = dict(data, scopes=active_scopes(data['scopes']))
    if set(active_scopes(data['expected_scopes']))!=set(previous):raise AppError('VERSION_CONFLICT','权限已改变，请刷新后重试',409)
    if interactive:
        changed = set(data['scopes']) ^ set(previous)
        if not changed or not changed <= CODEX_OPTIONAL_SCOPES:
            raise AppError('FORBIDDEN', '仅可调整本人 Codex 配对的可选操作权限', 403)
        if changed.intersection(data['scopes']):
            devices.check_interactive_device(db, key)
    elif not data['scopes'] or not set(data['scopes'])<=(SCOPES - {WORKSPACE_READ} | (set(key.scopes) & {WORKSPACE_READ})):
        raise AppError('VALIDATION_ERROR','包含无效scope')
    key.scopes=data['scopes']
    removed = set(previous) - set(key.scopes)
    if removed and (not interactive or 'workbench:claim' in removed):
        leases = select(TaskLease).where(TaskLease.credential_id==key.id, TaskLease.active)
        if interactive:
            # 仅终止这项委托领取的租约，保留逐次确认和接力的独立授权。
            direct_ids = select(IdempotencyRecord.result['data']['lease_id'].as_string()).where(
                IdempotencyRecord.credential_id == key.id, IdempotencyRecord.tool == 'claim_task_direct')
            leases = leases.where(TaskLease.id.in_(direct_ids))
        for lease in db.scalars(leases):
            lease.active = False
    db.add(AuditEvent(actor_id=actor.id,action='agent.credential.scopes',details={'credential_id':key.id,'previous_scopes':previous,'scopes':key.scopes}))
    db.commit();return credential_public(key)


def scoped_member_task(db, credential, actor, task_id, operation=None):
    author = _author(credential) and operation in (None, 'publish', 'edit')
    if not author:
        ensure_scope(credential,'tasks:manage')
    ensure_scope(credential,'tasks:read')
    service=TaskService(db,actor,member_operations='author' if author else True)
    task=db.get(Task,task_id)
    if not task or task.project_id not in actor.project_ids or task.project_id not in credential.project_ids or credential.task_types and task.type not in credential.task_types or not service.can_access(task):
        raise AppError('NOT_FOUND','任务不存在或未授权',404)
    if author or operation in ('publish','edit'):
        allowed=service.manages(task)
    elif operation=='accept':
        allowed=service.manages(task) or task.acceptor_id==actor.id
    elif operation=='start':
        allowed=service.can_access(task,True)
    else:
        allowed=True
    if not allowed:raise AppError('FORBIDDEN','本人当前没有该任务操作权限',403)
    return task


def member_task_actions(service, task, row):
    actions=[]
    if (service.manages(task) and task.status=='draft' and row.get('project_status')!='paused'
            and not row.get('assignment_blocked') and not row.get('has_strict_dependencies')):
        actions.append('publish_task')
    if service.manages(task) and task.status not in ('accepted','cancelled'):actions.append('edit_task')
    if service.author_only or row.get('dependency_blocked'):return actions
    if service.can_access(task,True) and task.assignee_id and task.status=='todo':actions.append('start_task')
    if (not row.get('assignment_blocked') and not row.get('has_strict_dependencies') and (service.manages(task) or task.acceptor_id==service.actor.id)
            and not row.get('requires_attribution_review') and task.status=='pending_review'):actions.append('complete_task')
    return actions


def has_tool_scope(credential, name):
    if name in AUTHOR_TOOLS and _author(credential):
        return True
    if name in ('preview_selected_task_drafts','create_batch_publish_intent'):
        return tool_visible(name,credential)
    return TOOL_SCOPE[name] in credential.scopes or (name in WORKSPACE_FLOW and WORKSPACE_READ in credential.scopes)


def ensure_scope(credential, scope):
    if scope not in credential.scopes:
        raise AppError('FORBIDDEN', f'缺少 {scope} 授权', 403)


def scoped_task(db, credential, actor, task_id, write=False, require_confirmation=True):
    task = db.get(Task, task_id)
    # 设备派发也会直接加载凭证，动态范围以本次鉴权后的项目为准。
    projects = actor.project_ids if credential.all_projects else credential.project_ids
    if not task or task.project_id not in projects or not personally_assigned_task(db, actor, task) or (require_confirmation and not ai_execution_ready(task, actor.id, credential.id)):
        raise AppError('NOT_FOUND', '任务不存在或未授权', 404)
    if credential.task_types and task.type not in credential.task_types:
        raise AppError('NOT_FOUND', '任务不存在或未授权', 404)
    if write and (not agent_executable(task) or db.get(Project,task.project_id).status=="paused"):raise AppError("AGENT_EXECUTION_FORBIDDEN","远程处理任务须由人员操作",403)
    if not TaskService(db, actor).can_access(task, write=write):
        raise AppError('NOT_FOUND', '任务不存在或未授权', 404)
    return task


def authorized_file(db, credential, actor, file_id, draft_creation=False):
    file = db.get(File, file_id)
    if not file or not file.ready:
        raise AppError('NOT_FOUND', '文件不存在或未授权', 404)
    contexts = file_contexts(db, file)
    visible = _visible_file_contexts(db, file, actor, actor.project_ids, credential, draft_creation=draft_creation)
    if file.kind == 'source' and file.id in credential.source_file_ids:
        # The explicit grant adds Agent read access, never member sharing.
        # Linked sources remain bound to a currently visible in-scope task.
        issuer = db.get(User, credential.created_by)
        if not issuer or not actor.project_ids:
            raise AppError('NOT_FOUND', '来源授权已失效', 404)
        issuer_actor = Principal(id=issuer.id, role=issuer.role, name=issuer.name)
        if contexts and (not visible or not _visible_file_contexts(db, file, issuer_actor, actor.project_ids, require_readable=True)):
            raise AppError('NOT_FOUND', '来源文件不在可见的授权项目范围', 404)
        if not contexts and issuer.role != 'admin':
            raise AppError('NOT_FOUND', '未关联来源授权已失效', 404)
        if not TaskService(db, issuer_actor).file_access(file):
            raise AppError('NOT_FOUND', '来源授权已失效', 404)
        return file
    if not contexts:
        if file.kind != 'source' and file.created_by == actor.id and TaskService(db, actor).file_access(file):
            return file
        raise AppError('NOT_FOUND', '文件不存在或未授权', 404)
    readable = _visible_file_contexts(db, file, actor, actor.project_ids, credential, require_readable=True, draft_creation=draft_creation)
    if not readable or not TaskService(db, actor).file_access(file):
        raise AppError('NOT_FOUND', '文件不存在或未授权', 404)
    return file


def lease_is_current(db, lease, task):
    if not lease or not lease.active or utc(lease.expires_at) <= datetime.now(timezone.utc):
        return False
    return _lease_authorized(db, lease, task)


def _lease_authorized(db, lease, task):
    if not task_executor(db, task, lease.assignee_id) or task.status not in ('todo', 'in_progress') or not ai_execution_ready(task, lease.assignee_id) or db.get(Project,task.project_id).status=='paused':
        return False
    relay = codex_relay.by_lease(db,lease.id)
    if relay and (relay.state not in ('running','frozen') or relay.expires_at <= now() or relay.version != task.version):
        return False
    owner = db.get(AgentCredential, lease.credential_id)
    user = db.get(User, lease.assignee_id)
    if not owner or not owner.active or credential_expired(owner) or not user or user.role == 'viewer' or user.must_change_password:
        return False
    if 'workbench:execute' in owner.scopes and not user.active:
        return False
    if owner.user_id != user.id or task.project_id not in _credential_projects(db,owner,user) or (owner.task_types and task.type not in owner.task_types):
        return False
    if user.role not in ('admin', 'organization_admin') and not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == task.project_id, ProjectMember.user_id == user.id)):
        return False
    invalidating = db.scalar(select(TaskEvent.id).where(TaskEvent.task_id == task.id, TaskEvent.action.in_(['reassign', 'cancel', 'pause']), TaskEvent.created_at > lease.created_at).limit(1))
    return not bool(invalidating)


def _renewable_subscription(db, lease, task, credential):
    # 过期的租约不能再写入。仅原订阅可通过完整领取流程取得新租约。
    return bool(lease and lease.active and lease.credential_id == credential.id
                and task.status == 'in_progress' and not task.blocked_reason
                and utc(lease.expires_at) <= datetime.now(timezone.utc)
                and 'workbench:execute' not in credential.scopes and 'tasks:claim' in credential.scopes
                and not codex_relay.by_lease(db,lease.id) and _lease_authorized(db,lease,task))


def _lease_summary(db, lease, credential):
    owned = lease.credential_id == credential.id
    result = dict(expires_at=lease.expires_at, owned_by_me=owned)
    if owned:
        if codex_relay.by_lease(db,lease.id):
            result.update(relay_bound=True, lease_version=lease.version)
        else:
            result.update(lease_id=lease.id, lease_version=lease.version)
    return result


def valid_lease(db, credential, actor, task_id, lease_id, *, advancing=True):
    if 'workbench:execute' in credential.scopes:
        devices.check_interactive_device(db, credential)
    task = scoped_task(db, credential, actor, task_id, write=True)
    lease = db.get(TaskLease, lease_id)
    if not lease or lease.task_id != task.id or lease.credential_id != credential.id:
        raise AppError('LEASE_CONFLICT', '不是当前 Agent 的执行租约', 409)
    if not lease_is_current(db, lease, task) or lease.assignee_id != actor.id:
        raise AppError('LEASE_EXPIRED', '租约已过期、失权或任务责任/状态已变化', 409)
    handoff.guard_write(db, lease)
    if advancing:
        from task_center.dependency_rules import guard_execution_round
        guard_execution_round(db, task)
    return task, lease


def _page_key(row):
    # 历史项目的创建时间可以为空，排序与游标须采用相同的比较值。
    return [row.get('updated_at', row.get('created_at')) or '', row['id']]


def _page(items, args):
    limit = args.get('limit', 50)
    start = 0
    cursor = args.get('cursor')
    if cursor:
        try:
            previous = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
            matches = [i for i, row in enumerate(items) if _page_key(row) > previous]
            start = matches[0] if matches else len(items)
        except (ValueError, TypeError, KeyError):
            raise AppError('VALIDATION_ERROR', '分页游标无效')
    selected = items[start:start+limit]
    next_cursor = None
    if start + limit < len(items) and selected:
        last = selected[-1]
        next_cursor = base64.urlsafe_b64encode(json.dumps(_page_key(last)).encode()).decode()
    return {'items': selected, 'next_cursor': next_cursor}


def _result_task(data):
    return {**data, 'task_id': data['id'], 'task_number': data.get('number')}


def _check_replay_access(db, credential, actor, args, draft_creation=False, member_operation=None, member_read=False):
    if args.get('task_id'):
        if member_operation or member_read:scoped_member_task(db,credential,actor,args['task_id'],member_operation)
        else:scoped_task(db, credential, actor, args['task_id'])
    project = args.get('project_id') or args.get('task', {}).get('project_id')
    if project and project not in actor.project_ids:
        raise AppError('FORBIDDEN', '项目未授权', 403)
    proposed = ([args['task']] if 'task' in args else args.get('drafts', []))
    if args.get('patch'):
        proposed = [*proposed, args['patch']]
    for item in proposed:
        ids = [*item.get('source_file_ids', []), *item.get('template_file_ids', [])]
        if ids:
            ensure_scope(credential, 'files:read')
            for file_id in ids:
                authorized_file(db, credential, actor, file_id, draft_creation=draft_creation)
    if credential.task_types and any(item.get('type') and item['type'] not in credential.task_types for item in proposed):
        raise AppError('FORBIDDEN', '任务类型未授权', 403)
    if args.get('upload_id'):
        upload = db.get(AgentUpload, args['upload_id'])
        if not upload or upload.credential_id != credential.id:
            raise AppError('NOT_FOUND', '上传不存在或未授权', 404)
        scoped_task(db, credential, actor, upload.task_id)


def dispatch(token: str, name: str, args: dict | None = None) -> dict:
    load_extensions()
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise AppError('VALIDATION_ERROR', '工具参数必须是对象')
    request_id = args.get('request_id')
    if name not in TOOL_SCHEMAS:
        raise AppError('VALIDATION_ERROR', '未知 MCP 工具')
    validate_arguments(name, args)
    if name in PLATFORM_SCHEMAS:
        from .platform import dispatch_platform
        return dispatch_platform(token, name, args)
    write = name in WRITE_TOOLS
    inspected = None
    if name == 'put_opc_output':
        from task_center.opc.reports import inspect_output
        inspected = inspect_output(token, args)
    with database.SessionLocal() as db:
        try:
            if write:
                db.connection().exec_driver_sql('BEGIN IMMEDIATE')
                db.info['defer_commit'] = True
            credential, actor = authenticate(db, token, mcp=True)
            if name in opc_contract.SCOPES or credential.id.startswith('opc-'):
                if not tool_visible(name, credential):
                    raise AppError('FORBIDDEN', '此连接没有该操作权限', 403)
                from task_center.opc.protocol import invoke
                if write:
                    validate_request_id(request_id)
                    db.info['opc_dispatch'] = True
                if inspected:
                    db.info['opc_upload'] = inspected
                try:
                    data = invoke(db, credential, actor, name, args)
                    if write:
                        db.commit()
                except BaseException:
                    path = db.info.get('opc_new_path')
                    if path is not None:
                        path.unlink(missing_ok=True)
                    raise
                return {'ok':True,'request_id':request_id,'data':data}
            if name == 'get_task_confirmation' and not tool_visible(name, credential):
                raise AppError('FORBIDDEN','此连接没有确认回执权限',403)
            if name in DIRECT_DELIVERY and not tool_visible(name, credential):
                raise AppError('FORBIDDEN', '未委托此 Codex 连接直接领取和批量送验', 403)
            if not has_tool_scope(credential, name):
                ensure_scope(credential, TOOL_SCOPE[name])
            if name == 'submit_results_batch':
                check_batch_scope(db, [item['task_id'] for item in args['items']],
                                  [f for item in args['items'] for f in item.get('file_ids', [])])
            if 'workbench:execute' in credential.scopes:
                if name == 'claim_task' and tool_visible('claim_task_direct', credential):
                    raise AppError('FORBIDDEN', '已委托直接领取，请使用 claim_task_direct', 403)
                if name in INTERACTIVE_BLOCKED:
                    raise AppError('FORBIDDEN', '交互执行须通过 start_here 本人确认领取，仅允许回报和送验', 403)
                if write and name != 'device_heartbeat':
                    devices.check_interactive_device(db, credential)
                if name == 'renew_claim' and args.get('lease_seconds', 900) > 900:
                    raise AppError('VALIDATION_ERROR', '交互租约单次续期最多 15 分钟')
            if name == 'create_batch_publish_intent':
                from task_center.feature08 import create_intent
                return {'ok': True, 'request_id': request_id, 'data': create_intent(db, credential, actor, args, token)}
            if name == 'create_task_intent':
                from task_center.workbench import create_intent
                return {'ok':True, 'request_id':request_id, 'data':create_intent(db,credential,actor,args,token)}
            extension = EXTENSIONS.get(name)
            if name == 'apply_task_decision':
                from task_center.workbench import decision_context
                if not tool_visible(name, credential):
                    raise AppError('FORBIDDEN', '未授权插件直接操作', 403)
                decision_service, decision_row = decision_context(db, credential, actor, args)
            elif name in codex_relay.TOOLS:
                codex_relay.lookup(db,credential,actor,args)
            elif extension:
                if not tool_visible(name, credential):
                    raise AppError('FORBIDDEN', '缺少扩展工具所需授权', 403)
                if args.get('project_id') and args['project_id'] not in actor.project_ids:
                    raise AppError('FORBIDDEN', '项目未授权', 403)
                if args.get('task_id'):
                    if TOOL_SCOPE[name] == 'tasks:manage':
                        scoped_member_task(db, credential, actor, args['task_id'])
                    else:
                        scoped_task(db, credential, actor, args['task_id'])
                if hasattr(extension, 'check_access'):
                    extension.check_access(db, credential, actor, name, args)
            elif not (name == 'get_team_flow' and WORKSPACE_READ in credential.scopes):
                member_read = (name == 'get_team_flow' or
                               (name == 'get_task' and _author_read(db, credential, actor, args['task_id'])) or
                               (name in ('get_task','list_task_events') and 'tasks:manage' in credential.scopes))
                _check_replay_access(db, credential, actor, args,
                                     draft_creation=name in ('create_task','draft_tasks'),
                                     member_operation=MEMBER_TOOLS.get(name), member_read=member_read)
            if write and name not in MEMBER_TOOLS and name != "apply_task_decision" and args.get("task_id"):
                task=db.get(Task,args["task_id"])
                if task and (not agent_executable(task) or db.get(Project,task.project_id).status=="paused"):raise AppError("AGENT_EXECUTION_FORBIDDEN","远程处理任务须由人员操作",403)
            if write and args.get("upload_id"):
                upload=db.get(AgentUpload,args["upload_id"])
                task=db.get(Task,upload.task_id) if upload else None
                if task and (not agent_executable(task) or db.get(Project,task.project_id).status=="paused"):raise AppError("AGENT_EXECUTION_FORBIDDEN","远程处理任务须由人员操作",403)
            if write:
                validate_request_id(request_id)
                digest = hashlib.sha256(json.dumps(args, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
                if extension:
                    # 授权收缩后不得重放旧范围下的业务结果。
                    context = [digest, actor.id, actor.role, sorted(actor.project_ids),
                               sorted(credential.scopes), sorted(credential.task_types)]
                    digest = hashlib.sha256(json.dumps(context).encode()).hexdigest()
                previous = db.scalar(select(IdempotencyRecord).where(IdempotencyRecord.credential_id == credential.id, IdempotencyRecord.tool == name, IdempotencyRecord.request_id == request_id))
                if previous:
                    if previous.parameter_hash != digest:
                        raise AppError('IDEMPOTENCY_KEY_REUSED', '相同 request_id 已用于不同参数', 409)
                    if name in ('create_task', 'draft_tasks'):
                        stored = previous.result.get('data', {})
                        created = [stored] if name == 'create_task' else stored.get('items', [])
                        for item in created:
                            scoped_task(db, credential, actor, item['id'], require_confirmation=False)
                    if name == 'reserve_codex_successor':
                        return {**previous.result,'data':dict(previous.result['data'],launch=False)}
                    if name in ('claim_codex_relay', 'claim_task_direct'):
                        valid_lease(db,credential,actor,args['task_id'],previous.result['data']['lease_id'])
                    if name == 'submit_results_batch':
                        for item in previous.result['data']['items']:
                            if item['ok']:
                                scoped_task(db, credential, actor, item['task_id'], write=True)
                    return previous.result
            if name == 'apply_task_decision':
                from task_center.workbench import apply_decision
                data = apply_decision(db, credential, actor, args, decision_service, decision_row)
            else:
                data = _execute(db, credential, actor, name, args)
            if write and args.get('lease_id') and name not in codex_relay.TOOLS:
                codex_relay.advance(db, name, args, data)
            result = {'ok': True, 'request_id': request_id, 'data': data}
            if write:
                db.add(IdempotencyRecord(credential_id=credential.id, tool=name, request_id=request_id, parameter_hash=digest, result=result))
                db.commit()
            return result
        except OperationalError as error:
            db.rollback()
            if 'locked' in str(error).lower() or 'busy' in str(error).lower():
                raise AppError('STORAGE_BUSY', '存储繁忙，请使用相同 request_id 有界重试', 503, {'retry_after': 1}) from error
            raise
        except Exception:
            db.rollback()
            raise


def validate_arguments(name, args):
    errors = sorted(Draft202012Validator(TOOL_SCHEMAS[name]).iter_errors(args), key=lambda error: str(error.path))
    if errors and name in opc_contract.SCOPES:
        raise AppError('VALIDATION_ERROR', '个人工具参数不符合契约')
    if errors:
        raise AppError('VALIDATION_ERROR', '工具参数无效', details={'errors': [error.message for error in errors[:10]]})


def _check_direct_claim(db, task, credential):
    from task_center.workbench import _blocked_dependencies
    from task_center.task_testing import guard_stage
    if not tool_visible('claim_task_direct', credential):
        raise AppError('FORBIDDEN', '此连接没有直接领取权限', 403)
    if _blocked_dependencies(db, [task.id]):
        raise AppError('DEPENDENCY_BLOCKED', '前置任务尚未验收', 409)
    guard_stage(db, task)
    codex_relay.guard_other_claims(db, task)
    handoff.guard_claim(db, task, credential, {})


def _submit_batch_item(db, credential, actor, item):
    """每项同一保存点内领取并送验。已持有租约时绝不替换，附件由调用方提前审校。"""
    task = scoped_task(db, credential, actor, item['task_id'], write=True)
    if task.version != item['expected_version']:
        raise AppError('VERSION_CONFLICT', '任务已更新，请刷新后重新核对', 409)
    if not item['test_evidence'].strip() or not item['delivery_review'].strip():
        raise AppError('VALIDATION_ERROR', '批量送验须填写验证证据和审校记录')
    submission = dict(item)
    if 'lease_id' in item:
        valid_lease(db, credential, actor, task.id, item['lease_id'])
        if codex_relay.by_lease(db, item['lease_id']):
            raise AppError('RELAY_RESERVED', '接力任务须由绑定会话单独送验', 409)
    else:
        if item.get('file_ids'):
            raise AppError('LEASE_REQUIRED', '含附件请先领取任务并审校产出', 409)
        # 已完成的成果在同一保存点内领取并送验，不会启动另一个开发会话。
        claim = _execute(db, credential, actor, 'claim_task_direct',
                         dict(task_id=task.id, expected_version=item['expected_version']), submission_only=True)
        submission.update(lease_id=claim['lease_id'], expected_version=claim['version'])
    # 批次持有 SQLite 写锁，只在这里复查说明。附件在领取后用独立只读调用审校。
    review = _execute(db, credential, actor, 'review_delivery',
                      {k: submission[k] for k in ('task_id', 'expected_version', 'lease_id', 'summary')})
    warnings = review['quality_warnings']
    if any(warning not in item.get('quality_warnings', []) for warning in warnings):
        raise AppError('REVIEW_REQUIRED', '请核实送验前提示后再提交', 409, {'quality_warnings': warnings})
    result = _execute(db, credential, actor, 'submit_result', submission)
    return {k: result[k] for k in ('task_id','version','status','delivery_id','delivery_version')}


def _submit_results_batch(db, credential, actor, items):
    if len({item['task_id'] for item in items}) != len(items):
        raise AppError('VALIDATION_ERROR', '批量送验不能重复指定同一任务')
    receipts = []
    for item in items:
        try:
            with db.begin_nested():
                receipt = _submit_batch_item(db, credential, actor, item)
            receipts.append(dict(ok=True, **receipt))
        except AppError as error:
            if not db.in_transaction():
                raise
            receipt = dict(task_id=item['task_id'], ok=False, code=error.code, message=error.message)
            if error.code == 'REVIEW_REQUIRED':
                receipt.update(error.details)
            receipts.append(receipt)
    submitted = sum(row['ok'] for row in receipts)
    db.add(AuditEvent(actor_id=actor.id, action='agent.workbench.submit_results_batch',
                      details=dict(agent_id=credential.id, submitted=submitted,
                                   task_ids=[row['task_id'] for row in receipts if row['ok']])))
    return dict(items=receipts, submitted=submitted, failed=len(items)-submitted)


def _execute(db, credential, actor, name, a, *, confirmed_interactive=False, relay=None, submission_only=False):
    if name == 'submit_results_batch':
        return _submit_results_batch(db, credential, actor, a['items'])
    if name in codex_relay.TOOLS:
        return codex_relay.execute(db,credential,actor,name,a)
    if name in EXTENSIONS:
        return EXTENSIONS[name].execute(db, credential, actor, name, a)
    if name == 'review_delivery':
        from pathlib import Path
        from task_center.agent_runner.worker import review_delivery
        task, _ = valid_lease(db, credential, actor, a['task_id'], a['lease_id'], advancing=False)
        if task.version != a['expected_version']:
            raise AppError('VERSION_CONFLICT', '任务已更新，请重新核对本轮交付', 409)
        ensure_scope(credential, 'files:read')
        paths, suffixes = [], []
        root = database.DATA_DIR / 'files'
        for ident in a.get('file_ids', []):
            file = authorized_file(db, credential, actor, ident)
            if (file.task_id != task.id or file.kind != 'output' or not file.ready or
                    not file.storage_key or Path(file.storage_key).name != file.storage_key or
                    file.storage_key in ('.', '..') or root.is_symlink()):
                raise AppError('NOT_FOUND','产出文件不存在或无权读取',404)
            paths.append(root / file.storage_key)
            suffixes.append(Path(file.filename).suffix)
        warnings = review_delivery(a['summary'], '', paths, original_suffixes=suffixes)
        return {'quality_warnings':warnings, 'version':task.version, 'file_count':len(paths)}
    if name in DEVICE_TOOLS:
        return devices.tool(db, actor, credential, name, a)
    if name in ('get_team_flow','get_node_activity'):
        from task_center.core.security import principal_for_user
        from task_center.team_flow import build_team_flow

        ensure_scope(credential, 'tasks:read')
        if a['project_id'] not in actor.project_ids:
            raise AppError('FORBIDDEN', '无权访问该项目', 403)
        human = principal_for_user(db.get(User, actor.id))
        if name == 'get_node_activity':
            from task_center.team_flow import get_node_activity
            return get_node_activity(db, human, a['project_id'], a['run_id'], a['node_id'],
                                     task_types=credential.task_types or None)
        from task_center.office_roster import attach_roster
        snapshot = build_team_flow(db, human, a['project_id'], task_id=a.get('task_id'), cursor_owner=credential.id,
                                   task_types=credential.task_types or None)
        attach_roster(db, human, snapshot, a['project_id'], existing_only=True)
        return snapshot
    if name == 'get_task_confirmation':
        from task_center.workbench import plugin_confirmation
        return plugin_confirmation(db,credential,actor,a['intent_id'])
    if name == 'get_workbench':
        from task_center.workbench import workbench
        return workbench(db, actor, a, credential)
    if name == 'get_task_form_options':
        from task_center.workbench import form_options
        return form_options(db, credential, actor, a['project_id'])
    delegated=name in MEMBER_TOOLS or name=='list_tasks' or name in ('get_task','list_task_events') and 'tasks:manage' in credential.scopes
    if (name in AUTHOR_TOOLS and _author(credential)) or (name == 'get_task' and _author_read(db,credential,actor,a['task_id'])):
        delegated = 'author'
    service = TaskService(db, actor, file_authorizer=lambda file: bool(authorized_file(db, credential, actor, file.id, draft_creation=name in ('create_task','draft_tasks'))),member_operations=delegated)
    if name=='list_tasks':
        ensure_scope(credential,'tasks:read')
        rows=service.list_tasks({'mine':False,'project_id':a.get('project_id'),'customer_id':a.get('customer_id'),'status':a.get('status')})
        rows=[row for row in rows if row['project_id'] in actor.project_ids and (not credential.task_types or row['type'] in credential.task_types)]
        for row in rows:
            row['allowed_actions']=member_task_actions(service,db.get(Task,row['id']),row)
            row['available_actions']=row['allowed_actions']
        return _page(sorted(rows,key=lambda row:(row.get('updated_at',''),row['id'])),a)
    if name in MEMBER_TOOLS:
        task=scoped_member_task(db,credential,actor,a['task_id'],MEMBER_TOOLS[name])
        if name=='edit_task':
            patch=dict(a['patch'])
            if credential.task_types and patch.get('type',task.type) not in credential.task_types:raise AppError('FORBIDDEN','目标任务类型未授权',403)
            service.update_task(task.id,{**patch,'expected_version':a['expected_version']})
        else:
            service.action(task.id,MEMBER_TOOLS[name],{k:v for k,v in a.items() if k not in ('task_id','request_id')})
        return _result_task(_execute(db,credential,actor,'get_task',{'task_id':task.id}))
    if name == 'list_projects':
        projects = [p for p in service.get_visible_projects() if p['id'] in credential.project_ids]
        for project in projects:
            project['customer_links'] = [
                {**serialize(link), 'customer_name': customer_name}
                for link, customer_name in db.execute(select(ProjectCustomer, Customer.name)
                    .join(Customer, Customer.id == ProjectCustomer.customer_id)
                    .where(ProjectCustomer.project_id == project['id']))
            ]
            project['teams'] = [{'id': team.id, 'name': team.name} for team in db.scalars(select(Team).join(ProjectTeam, ProjectTeam.team_id == Team.id).where(ProjectTeam.project_id == project['id']))]
            project['milestones'] = [serialize(milestone) for milestone in db.scalars(select(Milestone).where(Milestone.project_id == project['id']))]
        return _page(sorted(projects, key=_page_key), a)
    if name == 'list_my_tasks':
        rows = service.list_tasks({'mine': False, 'project_id': a.get('project_id'), 'customer_id': a.get('customer_id'), 'status':a.get('status') or ['draft','todo','in_progress','pending_review']})
        rows = [row for row in rows if row['project_id'] in credential.project_ids and personally_assigned_task(db, actor, db.get(Task, row['id'])) and row['agent_executable'] and (not credential.task_types or row['type'] in credential.task_types)]
        if a.get('status'):
            rows = [row for row in rows if row['status'] in a['status']]
        if a.get('updated_since'):
            try:
                since = utc(a['updated_since'])
            except (ValueError, TypeError):
                raise AppError('VALIDATION_ERROR', 'updated_since 必须为 ISO 时间')
            rows = [row for row in rows if utc(row['updated_at']) >= since]
        page = _page(sorted(rows, key=lambda row: (row.get('updated_at', ''), row['id'])), a)
        devices.dispatch_page(db, credential, page['items'])
        for row in page['items']:
            lease = db.scalar(select(TaskLease).where(TaskLease.task_id == row['id'], TaskLease.active == True))
            if lease_is_current(db, lease, db.get(Task, row['id'])):
                row['execution_lease'] = _lease_summary(db,lease,credential)
        return page
    if name == 'get_task':
        task = scoped_member_task(db,credential,actor,a['task_id']) if delegated else scoped_task(db, credential, actor, a['task_id'])
        result = service.get_task(task.id)
        files = service.task_files(task.id)
        visible = []
        for file in files:
            try:
                authorized_file(db, credential, actor, file.id)
                visible.append({**{key: getattr(file, key) for key in ['id', 'kind', 'filename', 'size', 'content_type', 'parse_status', 'created_at']}, 'download_url': f'/api/v1/agent/files/{file.id}/download'})
            except AppError:
                pass
        result['files'] = visible
        lease = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id, TaskLease.active == True))
        result['execution_lease'] = None
        if lease_is_current(db, lease, task):
            result['execution_lease'] = _lease_summary(db,lease,credential)
        elif not result['dependency_blocked'] and _renewable_subscription(db, lease, task, credential):
            result['can_resume_expired_lease'] = True
        deliveries = service.list_deliveries(task.id)
        result['latest_delivery'] = deliveries[0] if deliveries else None
        if 'workbench:execute' in credential.scopes:
            from task_center.agent_runner.worker import quality_checklist
            result['quality_checklist'] = quality_checklist(result)
        if deliveries and 'tasks:claim' in credential.scopes and 'workbench:read' not in credential.scopes:
            # v1 executors understand only accept/reject. Do not alter the stored decision or UI history.
            for review in deliveries[0]['reviews']:
                if review['result'] == 'return_accepted':
                    review.update(result='reject', after_acceptance=True)
        result['plan_versions'] = [serialize(plan) for plan in db.scalars(select(PlanVersion).where(PlanVersion.task_id == task.id).order_by(PlanVersion.version))]
        actions = []
        if delegated:
            actions.extend(member_task_actions(service,task,result))
        if task.status == 'draft' and task.created_by == actor.id and ai_execution_ready(task, actor.id) and db.get(Project,task.project_id).status!='paused' and 'tasks:write' in credential.scopes:
            actions.append('update_task')
        if task_executor(db, task, actor.id) and task.status in ('todo', 'in_progress') and ai_execution_ready(task, actor.id) and db.get(Project,task.project_id).status!='paused':
            held = result['execution_lease']
            if tool_visible('request_run', credential) and not codex_relay.active(db, task):
                free = not held and not handoff.pending(db, task.id)
                options = devices.workbench_dispatch_options(db, credential, actor, [(result, free)])
                if task.id in options:
                    extra, result['dispatch_device_ids'] = options[task.id]
                    actions.extend(extra)
            if not held and task.type in ('development','bug') and busy_code_tasks(db, actor.id, [task.id]):
                result['waiting_for_workspace'] = True
            if not held and tool_visible('claim_task_direct', credential):
                try:
                    devices.check_interactive_device(db, credential)
                    devices.authorized_task(db, actor, credential, task.id)
                    _check_direct_claim(db, task, credential)
                except AppError:
                    pass
                else:
                    if not devices.reservation(db, task.id):
                        if not result.get('waiting_for_workspace'):
                            actions.append('claim_task_direct')
                        if not result.get('assignment_blocked'):
                            actions.append('submit_results_batch')
            elif (not held and not result.get('waiting_for_workspace') and not task.blocked_reason
                  and not result['dependency_blocked'] and 'tasks:claim' in credential.scopes
                  and devices.dispatch_info(db, credential, task)['available']):
                actions.append('claim_task')
            elif held and held['owned_by_me'] and (result.get('stage_stale') or result.get('dependency_round_blocked')):
                if 'tasks:claim' in credential.scopes:
                    actions.append('release_claim')
            elif held and held['owned_by_me']:
                if 'tasks:claim' in credential.scopes:
                    actions.extend(['renew_claim', 'release_claim'])
                if 'tasks:write' in credential.scopes:
                    actions.extend(['update_task', 'update_progress', 'change_task_status'])
                if 'files:write' in credential.scopes:
                    actions.append('prepare_upload')
                if ('results:submit' in credential.scopes and task.status == 'in_progress'
                        and not result['dependency_blocked'] and not result.get('assignment_blocked')):
                    actions.append('submit_result')
                    if not held.get('relay_bound') and tool_visible('submit_results_batch', credential):
                        actions.append('submit_results_batch')
        if 'workbench:execute' in credential.scopes:
            actions = [a for a in actions if a not in INTERACTIVE_BLOCKED]
        result['allowed_actions'] = actions
        result['available_actions'] = actions
        return result
    if name == 'list_task_events':
        rows = service.list_events(a['task_id'])
        if a.get('after_event_id'):
            found = next((i for i, row in enumerate(rows) if row['id'] == a['after_event_id']), None)
            if found is None:
                raise AppError('VALIDATION_ERROR', '事件游标不存在')
            rows = rows[found+1:]
        return {'items': rows[:a.get('limit', 50)], 'has_more': len(rows) > a.get('limit', 50)}
    if name in ('create_task', 'draft_tasks'):
        items = [a['task']] if name == 'create_task' else a['drafts']
        if name == 'draft_tasks':
            ids = [item['client_item_id'] for item in items]
            if len(ids) != len(set(ids)):
                raise AppError('VALIDATION_ERROR', 'client_item_id 不得重复')
        results = []
        for item in items:
            item = dict(item)
            item.pop('client_item_id', None)
            if name == 'draft_tasks':
                item['project_id'] = a['project_id']
            if item['project_id'] not in credential.project_ids:
                raise AppError('FORBIDDEN', '草稿项目未授权', 403)
            if credential.task_types and item['type'] not in credential.task_types:
                raise AppError('FORBIDDEN', '任务类型未授权', 403)
            source = item.pop('source_task_id', None)
            if source:
                scoped_task(db, credential, actor, source)
                item['fields'] = {**item.get('fields', {}), 'source_task_id': source}
            created = _result_task(service.create_task(item))
            results.append(created)
        if name == 'create_task':
            return results[0]
        return {'items': [{**result, 'client_item_id': item['client_item_id']} for result, item in zip(results, items)]}
    if name == 'update_task':
        task = scoped_task(db, credential, actor, a['task_id'], write=True)
        patch = dict(a['patch'])
        if credential.task_types and patch.get('type', task.type) not in credential.task_types:
            raise AppError('FORBIDDEN', '不能将草稿改为未授权任务类型', 403)
        if task.status != 'draft':
            valid_lease(db, credential, actor, task.id, a.get('lease_id'))
            if not set(patch) <= {'description'}:
                raise AppError('FORBIDDEN', '发布后 Agent 只能更新执行说明，不能修改计划、标准或责任人', 403)
        patch['expected_version'] = a['expected_version']
        return _result_task(service.update_task(task.id, patch))
    if name == 'recommend_assignees':
        if a['project_id'] not in credential.project_ids:
            raise AppError('FORBIDDEN', '项目未授权', 403)
        return service.recommend(a)
    if name in ('claim_task', 'claim_task_direct'):
        task = scoped_task(db, credential, actor, a['task_id'])
        if not task_executor(db, task, actor.id) or task.status not in ('todo', 'in_progress'):
            raise AppError('FORBIDDEN', '只能领取本人主执行或共同执行的待执行任务', 403)
        if not agent_executable(task):
            raise AppError('FORBIDDEN', '该任务禁止 Agent 执行', 403)
        if task.version != a['expected_version']:
            raise AppError('VERSION_CONFLICT', '任务已更新，请刷新后重新决策', 409)
        if task.blocked_reason:
            raise AppError('TASK_BLOCKED', '任务受阻，解除阻塞后再领取', 409)
        # 进行中任务重新领取时不会再走 start，须重新核对上游是否已退回。
        from task_center.task_testing import guard_stage
        guard_stage(db, task)
        from task_center.workbench import _blocked_dependencies
        if _blocked_dependencies(db, [task.id]):
            raise AppError('DEPENDENCY_BLOCKED', '前置任务尚未验收', 409)
        if 'resume_lease_id' in a:
            previous = db.get(TaskLease, a['resume_lease_id'])
            if (not previous or previous.task_id != task.id or previous.assignee_id != actor.id
                    or not _renewable_subscription(db, previous, task, credential)
                    or not devices.device_for(db, credential)):
                raise AppError('LEASE_CONFLICT', '原订阅租约已变更，不能续接', 409)
            handoff.guard_write(db, previous)
        if 'workbench:execute' in credential.scopes:
            if not confirmed_interactive and name != 'claim_task_direct':
                raise AppError('FORBIDDEN', '须本人确认本次领取', 403)
            devices.check_interactive_device(db, credential)
            devices.authorized_task(db, actor, credential, task.id)
            if devices.reservation(db, task.id):
                raise AppError('RUN_RESERVED', '已有设备执行请求，请先取消', 409)
        else:
            devices.guard_claim(db, credential, task, a)
        if name == 'claim_task_direct':
            _check_direct_claim(db, task, credential)
        else:
            if relay is None:
                codex_relay.guard_other_claims(db,task)
            handoff.guard_claim(db, task, credential, a)
        existing = db.scalar(select(TaskLease).where(TaskLease.task_id == task.id))
        if lease_is_current(db, existing, task):
            raise AppError('LEASE_CONFLICT', '任务已有有效执行租约', 409)
        if not submission_only and task.type in ('development','bug') and busy_code_tasks(db, actor.id, [task.id]):
            raise AppError('WORKSPACE_BUSY', '同一工作区已有任务在执行，送验或释放后可继续领取', 409)
        if task.assignee_id is None:
            service.action(task.id,'claim',{'expected_version':task.version})
        if task.status == 'todo':
            updated = service.action(task.id, 'start', {'expected_version': task.version})
        else:
            updated = service.get_task(task.id)
        if existing:
            db.delete(existing)
            db.flush()
        lease = TaskLease(id=new_id(), task_id=task.id, credential_id=credential.id, assignee_id=actor.id, version=1, active=True, expires_at=(datetime.now(timezone.utc)+timedelta(seconds=a.get('lease_seconds', 900))).isoformat(), created_at=now())
        db.add(lease)
        db.flush()
        if name == 'claim_task_direct':
            db.add(AuditEvent(actor_id=actor.id, action='agent.workbench.claim_task_direct',
                              details=dict(agent_id=credential.id, task_id=task.id, version=task.version)))
        return {**_result_task(updated), 'lease_id': lease.id, 'lease_version': lease.version, 'expires_at': lease.expires_at}
    if name in ('renew_claim', 'release_claim'):
        task, lease = valid_lease(db, credential, actor, a['task_id'], a['lease_id'], advancing=name == 'renew_claim')
        if lease.version != a['lease_version']:
            raise AppError('VERSION_CONFLICT', '租约版本已变化', 409)
        lease.version += 1
        if name == 'renew_claim':
            lease.expires_at = (datetime.now(timezone.utc)+timedelta(seconds=a.get('lease_seconds', 900))).isoformat()
        else:
            lease.active = False
        return {'task_id': task.id, 'lease_id': lease.id, 'lease_version': lease.version, 'expires_at': lease.expires_at, 'active': lease.active}
    if name in ('update_progress', 'change_task_status', 'submit_result'):
        task, lease = valid_lease(db, credential, actor, a['task_id'], a['lease_id'])
        if name == 'change_task_status':
            if task.version != a['expected_version']:
                raise AppError('VERSION_CONFLICT', '任务已更新，请刷新后重新决策', 409, {'current_version': task.version})
            # claim_task keeps its historical auto-start behavior. An explicit
            # confirmation of that target state is side-effect free, but still
            # requires the current task version and an active execution lease.
            if task.status == 'in_progress':
                return _result_task(service.get_task(task.id))
            return _result_task(service.action(task.id, 'start', {'expected_version': a['expected_version']}))
        data = {key: value for key, value in a.items() if key not in ('request_id', 'task_id', 'lease_id')}
        if name == 'update_progress':
            return _result_task(service.action(task.id, 'progress', data))
        if task.type == 'document':
            from pathlib import Path
            from task_center.files import OFFICE_EXTENSIONS, validate_agent_filename
            filenames = db.scalars(select(File.filename).where(File.task_id==task.id, File.kind=='output',
                File.ready.is_(True), File.id.in_(data.get('file_ids') or []))).all()
            for filename in filenames:
                validate_agent_filename(task, filename)
            if not any(Path(filename).suffix.lower() in OFFICE_EXTENSIONS for filename in filenames):
                raise AppError('OFFICE_DOCUMENT_REQUIRED','文档任务至少需要一份可编辑的 Word、Excel 或 PowerPoint 原件')
        result = _result_task(service.action(task.id, 'submit', data))
        lease.active = False
        deliveries = service.list_deliveries(task.id)
        if deliveries:
            result['delivery_id'] = deliveries[0]['id']
            result['delivery_version'] = deliveries[0]['version']
            result['delivery_review'] = deliveries[0]['delivery_review']
            result['delivery_review_hints'] = deliveries[0]['delivery_review_hints']
        return result
    if name == 'get_file_text':
        file = authorized_file(db, credential, actor, a['file_id'])
        offset = 0
        if a.get('cursor'):
            try:
                offset = int(a['cursor'])
                if offset < 0:
                    raise ValueError()
            except ValueError:
                raise AppError('VALIDATION_ERROR', '文件游标无效')
        limit = a.get('limit', 20000)
        text = file.text or ''
        return {'file_id': file.id, 'text': text[offset:offset+limit], 'evidence': file.evidence, 'parse_status': file.parse_status, 'next_cursor': str(offset+limit) if len(text) > offset+limit else None}
    if name == 'prepare_upload':
        from task_center.files import validate_agent_filename, check_upload_size
        task, _ = valid_lease(db, credential, actor, a['task_id'], a['lease_id'])
        validate_agent_filename(task, a['filename'])
        check_upload_size(a['filename'], a['size'])
        upload = AgentUpload(id=new_id(), credential_id=credential.id, task_id=a['task_id'], lease_id=a['lease_id'], filename=a['filename'], size=a['size'], sha256=a['sha256'].lower(), content_type=a['content_type'], expires_at=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat())
        db.add(upload)
        db.flush()
        return {'upload_id': upload.id, 'upload_url': f'/api/v1/agent/uploads/{upload.id}', 'method': 'PUT', 'expires_at': upload.expires_at}
    if name == 'complete_upload':
        upload = db.get(AgentUpload, a['upload_id'])
        if not upload or upload.credential_id != credential.id:
            raise AppError('NOT_FOUND', '上传不存在', 404)
        valid_lease(db, credential, actor, upload.task_id, a['lease_id'])
        if upload.lease_id != a['lease_id'] or utc(upload.expires_at) <= datetime.now(timezone.utc):
            raise AppError('LEASE_EXPIRED', '上传句柄已失效', 409)
        if not upload.file_id or not upload.received:
            raise AppError('VALIDATION_ERROR', '文件尚未完成受控上传')
        file = db.get(File, upload.file_id)
        if not file or not file.ready:
            raise AppError('FILE_REJECTED', '文件未通过校验')
        return {'upload_id': upload.id, 'file_id': file.id, 'ready': True}
    raise AppError('VALIDATION_ERROR', '工具尚未注册')
