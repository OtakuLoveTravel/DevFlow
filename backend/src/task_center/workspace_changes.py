"""Closed, permission-checked operations for DevFlow workspace approval intents."""
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import AuditEvent, Project, ProjectTeam, Team, User
from task_center.organization import managed_target
from task_center.workspace import require_project_manager

ACTIONS = ('rename_project', 'rename_team', 'set_model_timeout')


def assess(db, credential, actor, arguments):
    """Resolve an allowlisted change with exact old/new values and live permissions."""
    if set(arguments) != {'action','project_id','target_id','expected','value'}:
        raise AppError('VALIDATION_ERROR', '仅可提交指定的变更字段', 400)
    action, project_id, target_id = (arguments[k] for k in ('action','project_id','target_id'))
    value, expected = arguments['value'], arguments['expected']
    user = db.get(User, actor.id, populate_existing=True)
    if (not user or not user.active or user.must_change_password or user.role == 'viewer'
            or not credential.active or credential.user_id != actor.id or credential.created_by != actor.id
            or not {'workspace:read','tasks:read','tasks:write'} <= set(credential.scopes)):
        raise AppError('FORBIDDEN','需要本人有效的工作区配对',403)
    from task_center.entrypoints.mcp.service import _credential_projects, credential_expired
    projects = _credential_projects(db,credential,user)
    if credential_expired(credential) or project_id not in projects:
        raise AppError('FORBIDDEN','配对已失效或超出项目授权',403)
    human = principal_for_user(user)
    require_project_manager(db,human,project_id)
    if action == 'rename_project' and target_id == project_id:
        target = managed_target(db,human,Project,target_id)
        old = target.name
    elif action == 'rename_team':
        linked = set(db.scalars(select(ProjectTeam.project_id).where(ProjectTeam.team_id==target_id)))
        # Renaming a shared team affects every attached project.
        if project_id not in linked or not linked <= projects:
            raise AppError('FORBIDDEN','团队包含未配对授权的项目',403)
        target = managed_target(db,human,Team,target_id)
        old = target.name
    elif action == 'set_model_timeout' and target_id == 'model_config':
        if human.role != 'admin' or not credential.all_projects:
            raise AppError('FORBIDDEN','全局模型设置需要组织管理员和本人全部项目授权',403)
        from task_center.integrations.providers import model_config
        old = model_config(db).get('timeout_seconds',60)
        if type(value) is not int or type(expected) is not int or not 1 <= value <= 300:
            raise AppError('VALIDATION_ERROR','超时须为 1–300 秒',400)
        target = None
    else:
        raise AppError('VALIDATION_ERROR','该操作未开放',400)
    if action.startswith('rename_'):
        if not isinstance(value,str) or not isinstance(expected,str) or not value.strip() or len(value)>100 or any(ord(c)<32 for c in value):
            raise AppError('VALIDATION_ERROR','名称须为 1–100 字且不含控制字符',400)
        value = value.strip()
    if old != expected:
        raise AppError('VERSION_CONFLICT','原值已变化，请刷新后重新确认',409)
    if old == value:
        raise AppError('VALIDATION_ERROR','新值与原值相同',400)
    return dict(action=action, project_id=project_id,target_id=target_id,expected=old,value=value), target


def apply_confirmed(db, credential, human, arguments):
    """Apply only after the caller consumes an owner-approved intent in this transaction.

    Caller must hold the database write lock. This function does not accept a
    bearer principal, issue a confirmation, perform network I/O, or commit.
    """
    if human.agent_id:
        raise AppError('FORBIDDEN','必须由本人确认',403)
    change,target = assess(db,credential,human,arguments)
    if target is not None:
        target.name = change['value']
    else:
        from task_center.integrations.providers import model_config
        from task_center.integrations.records import Setting
        row = db.get(Setting,'model_config')
        value = {**model_config(db),'timeout_seconds':change['value']}
        if row:
            row.value = value
        else:
            db.add(Setting(key='model_config',value=value))
    db.add(AuditEvent(actor_id=human.id, action='workspace.verified_change',
                      details={**change,'credential_id':credential.id}))
    return change
