"""团队、项目、发件人路由与成员授权。组合办理只在最外层提交。"""
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.orm import load_only

from task_center.core.errors import AppError
from task_center.integrations.mail import allowed_mail_hosts, check_account_route
from task_center.integrations.records import MailAccount
from task_center.models import (
    AuditEvent, Project, ProjectMember, ProjectTeam, Task, Team, TeamMember, User,
)
from task_center.services import TaskService


def _require_editor(actor):
    if actor.agent_id or actor.role == 'viewer':
        raise AppError('FORBIDDEN', '无组织管理权限', 403)


def begin_write(db, actor):
    _require_editor(actor)
    TaskService(db, actor).write_lock()
    # 获得写锁后再检查角色，避免等待其他请求提交时沿用已撤回的授权。
    if db.scalar(select(User.role).where(User.id == actor.id)) != actor.role:
        raise AppError('FORBIDDEN', '账户角色已变更，请刷新后重试', 403)


def managed_target(db, actor, model, ident):
    _require_editor(actor)
    is_team = model is Team
    label = '团队' if is_team else '项目'
    if not isinstance(ident, str) or not ident:
        raise AppError('VALIDATION_ERROR', f'{label}标识无效')
    target = db.get(model, ident)
    if not target:
        raise AppError('NOT_FOUND', f'{label}不存在', 404)
    if actor.role != 'admin':
        membership, scope = ((TeamMember, TeamMember.team_id) if is_team
                             else (ProjectMember, ProjectMember.project_id))
        managed = db.scalar(select(membership.id).where(
            scope == ident, membership.user_id == actor.id, membership.role == 'manager'))
        if not managed:
            raise AppError('FORBIDDEN', f'无{label}管理权限', 403)
    return target


def new_team(db, actor, data):
    if actor.role != 'admin':
        raise AppError('FORBIDDEN', '仅组织管理员可创建团队', 403)
    begin_write(db, actor)
    if not data.get('name'):
        raise AppError('VALIDATION_ERROR', '团队名称不能为空')
    manager_id = data.get('manager_id', actor.id)
    manager = db.get(User, manager_id) if isinstance(manager_id, str) else None
    if not manager or manager.role not in ('admin', 'manager'):
        raise AppError('VALIDATION_ERROR', '请选择有效主管')
    if data.get('default_mail_account_id') not in (None, ''):
        raise AppError('MAIL_ROUTE_FORBIDDEN', '请先创建团队并授权邮箱，再选择团队发件人')
    team = Team(name=data['name'], manager_id=manager_id)
    db.add(team)
    db.flush()
    db.add(TeamMember(team_id=team.id, user_id=manager_id, role='manager'))
    return team


def new_project(db, actor, data):
    from task_center.workspace import require_management_access, validate_git_url
    begin_write(db, actor)
    require_management_access(db, actor)
    if not data.get('name'):
        raise AppError('VALIDATION_ERROR', '项目名称不能为空')
    status = data.get('status', 'active')
    if status not in ('active', 'paused'):
        raise AppError('VALIDATION_ERROR', '项目状态无效')
    team_ids = data.get('team_ids', [])
    if (not isinstance(team_ids, list) or any(not isinstance(tid, str) or not tid for tid in team_ids)
            or len(set(team_ids)) != len(team_ids)):
        raise AppError('VALIDATION_ERROR', '关联团队无效或重复')
    for tid in team_ids:
        managed_target(db, actor, Team, tid)
    project = Project(name=data['name'], description=data.get('description', ''),
                      git_url=validate_git_url(data.get('git_url', '')), status=status)
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=actor.id, role='manager'))
    for tid in team_ids:
        db.add(ProjectTeam(project_id=project.id, team_id=tid))
    set_project_managers(db, actor, project, data.get('manager_ids', [actor.id]))
    if 'mail_account_id' in data:
        set_sender(db, actor, project, data['mail_account_id'])
    return project


class FirstProject(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    create_team: bool = False
    team_id: str | None = Field(default=None, min_length=1)
    request_id: str = Field(min_length=1, max_length=128)


def first_project(db, actor, data: FirstProject):
    """空库首次设置。新建同名团队必须由管理员选择，已有团队只接受明确的编号。"""
    from task_center.today_plan import once
    if actor.role != 'admin' or actor.delegated_by:
        raise AppError('FORBIDDEN', '无组织管理权限', 403)
    begin_write(db, actor)

    def create():
        if db.scalar(select(Project.id).limit(1)):
            raise AppError('WORKSPACE_CHANGED', '已有项目，请刷新工作台', 409)
        if data.create_team == bool(data.team_id):
            raise AppError('VALIDATION_ERROR', '请选择已有团队或创建同名团队', 422)
        team_id = data.team_id
        if data.create_team:
            if db.scalar(select(Team.id).limit(1)):
                raise AppError('WORKSPACE_CHANGED', '已有团队，请刷新后选择', 409)
            team_id = new_team(db, actor, {'name': data.name}).id
        project = new_project(db, actor, {'name': data.name, 'team_ids': [team_id]})
        return {'project_id': project.id}

    try:
        result = once(db, actor, 'first_project', data.model_dump(), create)
    except Exception:
        db.rollback()
        raise
    return managed_target(db, actor, Project, result['project_id'])


def _sender_team_scope(db, actor):
    _require_editor(actor)
    if actor.role == 'admin':
        return set(db.scalars(select(Team.id)))
    projects = select(ProjectMember.project_id).where(
        ProjectMember.user_id == actor.id, ProjectMember.role == 'manager')
    teams = select(TeamMember.team_id).where(
        TeamMember.user_id == actor.id, TeamMember.role == 'manager')
    linked = select(ProjectTeam.team_id).where(ProjectTeam.project_id.in_(projects))
    ids = set(db.scalars(teams.union(linked)))
    if not ids and actor.role != 'manager' and not db.scalar(projects.limit(1)):
        raise AppError('FORBIDDEN', '无团队或项目管理权限', 403)
    return ids


def _authorized_teams(db, account, hosts):
    if (not account or not isinstance(account.team_ids, list)
            or not all(isinstance(tid, str) for tid in account.team_ids)
            or not account.smtp_host or not account.email or '@' not in account.email
            or '\n' in account.email or '\r' in account.email):
        return set()
    try:
        check_account_route(db, account, None, allowed_hosts=hosts)
    except AppError:
        return set()
    return set(account.team_ids)


def mail_senders(db, actor):
    scope = _sender_team_scope(db, actor)
    if not scope:
        return []
    hosts = allowed_mail_hosts(db)
    # 一次加载所有者，复用实际投递检查。对外只返回选人需要的字段和有权管理的团队。
    query = (select(MailAccount, User).join(User, User.id == MailAccount.owner_id)
             .options(load_only(User.id, User.name, User.role),
                      load_only(MailAccount.id, MailAccount.owner_id, MailAccount.email,
                                MailAccount.team_ids, MailAccount.smtp_host, MailAccount.status,
                                MailAccount.verified_at, MailAccount.secret_env, MailAccount.secret_file,
                                MailAccount.oauth_client_secret_env))
             .where(MailAccount.status == 'active', MailAccount.verified_at.is_not(None))
             .order_by(User.name, MailAccount.email, MailAccount.id))
    result = []
    for account, owner in db.execute(query):
        ids = scope.intersection(_authorized_teams(db, account, hosts))
        if ids:
            result.append(dict(id=account.id, owner_id=owner.id, owner_name=owner.name,
                               email=account.email, team_ids=sorted(ids)))
    return result


def check_sender(db, actor, account_id, team_ids):
    if not isinstance(account_id, str) or not account_id.strip():
        raise AppError('VALIDATION_ERROR', '请选择有效发件人')
    authorized = _authorized_teams(db, db.get(MailAccount, account_id), allowed_mail_hosts(db))
    # 尚未关联团队的项目只能先选当前可见的发件人。新增团队时需再次检查。
    valid = (set(team_ids).issubset(authorized) if team_ids
             else bool(authorized.intersection(_sender_team_scope(db, actor))))
    if not valid:
        raise AppError('MAIL_ROUTE_FORBIDDEN', '发件人不可用或未获全部关联团队授权')


def project_teams(db, project_id):
    return list(db.scalars(select(ProjectTeam.team_id).where(ProjectTeam.project_id == project_id)))


def set_sender(db, actor, target, account_id, *, keep_existing=False):
    is_team = isinstance(target, Team)
    field = 'default_mail_account_id' if is_team else 'mail_account_id'
    previous = getattr(target, field)
    if account_id == '':
        account_id = None
    # 旧客户端保存名称时可能原样带回失效账号。保留原值，不把它当作新授权。
    if keep_existing and previous == account_id:
        return
    if account_id is not None:
        teams = [target.id] if is_team else project_teams(db, target.id)
        check_sender(db, actor, account_id, teams)
    if previous != account_id:
        setattr(target, field, account_id)
        kind = 'team' if is_team else 'project'
        db.add(AuditEvent(actor_id=actor.id, action=f'{kind}.mail.configure',
                          details={f'{kind}_id': target.id, 'account_id': account_id}))


def _member_roles(items):
    if not isinstance(items, list):
        raise AppError('VALIDATION_ERROR', '请提供完整的当前和预期成员列表')
    roles = {}
    for item in items:
        uid = item.get('user_id') if isinstance(item, dict) else None
        if not isinstance(uid, str) or not uid.strip() or uid in roles:
            raise AppError('VALIDATION_ERROR', '成员标识无效或重复')
        if item.get('role') not in ('member', 'manager'):
            raise AppError('VALIDATION_ERROR', '成员角色无效')
        roles[uid] = item['role']
    return roles


def _members(db, target):
    if isinstance(target, Team):
        query = select(TeamMember).where(TeamMember.team_id == target.id)
    else:
        query = select(ProjectMember).where(ProjectMember.project_id == target.id)
    return {row.user_id: row for row in db.scalars(query)}


def _check_members(db, actor, target, rows, desired, single_user):
    roles = dict(db.execute(select(User.id, User.role).where(User.id.in_(desired))).all())
    if len(roles) != len(desired):
        raise AppError('VALIDATION_ERROR', '请选择有效成员')
    managers = {uid for uid, role in desired.items() if role == 'manager'}
    for uid in managers:
        if roles[uid] == 'viewer' and (uid not in rows or rows[uid].role != 'manager'):
            raise AppError('VALIDATION_ERROR', '只读用户不能被授予管理权限')
    if isinstance(target, Team):
        # 老库可能仅记录 teams.manager_id。单项修改其他成员时不补授权限，也不阻断操作。
        if single_user in (None, target.manager_id) and target.manager_id not in managers:
            raise AppError('VALIDATION_ERROR', '不能移除或降级当前团队主管')
    else:
        if not any(roles[uid] != 'viewer' for uid in managers):
            raise AppError('VALIDATION_ERROR', '不能移除项目最后一位负责人')
        if len(managers) > 100:
            raise AppError('VALIDATION_ERROR', '项目负责人最多100位')
        if actor.id in rows and actor.id not in desired:
            raise AppError('VALIDATION_ERROR', '不能移除当前管理者')


def _apply_members(db, actor, target, rows, desired, *, single_user=None):
    _check_members(db, actor, target, rows, desired, single_user)
    is_team = isinstance(target, Team)
    kind = 'team' if is_team else 'project'
    model = TeamMember if is_team else ProjectMember
    scope = {f'{kind}_id': target.id}
    removed = rows.keys() - desired.keys()
    if not is_team and removed:
        from task_center.entrypoints.mcp.models import TaskLease
        tasks = select(Task.id).where(Task.project_id == target.id)
        db.execute(update(TaskLease).where(
            TaskLease.active.is_(True), TaskLease.task_id.in_(tasks), TaskLease.assignee_id.in_(removed)
        ).values(active=False).execution_options(synchronize_session='fetch'))
    for uid in removed:
        row = rows.pop(uid)
        db.delete(row)
        db.add(AuditEvent(actor_id=actor.id, action=f'{kind}.member.remove',
                          details={**scope, 'user_id': uid, 'previous_role': row.role}))
    for uid, role in desired.items():
        row = rows.get(uid)
        if row and row.role == role:
            continue
        previous = row.role if row else None
        if not row:
            row = rows[uid] = model(**scope, user_id=uid)
            db.add(row)
        row.role = role
        action = 'invite' if previous is None else 'role'
        db.add(AuditEvent(actor_id=actor.id, action=f'{kind}.member.{action}',
                          details={**scope, 'user_id': uid, 'previous_role': previous, 'role': role}))


def replace_members(db, actor, target, data):
    rows = _members(db, target)
    expected = _member_roles(data.get('expected_members'))
    if expected != {uid: row.role for uid, row in rows.items()}:
        raise AppError('VERSION_CONFLICT', '成员列表已变更，请刷新后重试', 409)
    desired = _member_roles(data.get('members'))
    _apply_members(db, actor, target, rows, desired)
    return {'members': [dict(user_id=uid, role=role) for uid, role in desired.items()],
            'manager_ids': [uid for uid, role in desired.items() if role == 'manager']}


def upsert_member(db, actor, target, data):
    values = _member_roles([{'role': 'member', **data}])
    rows = _members(db, target)
    desired = {uid: row.role for uid, row in rows.items()}
    desired.update(values)
    _apply_members(db, actor, target, rows, desired, single_user=data['user_id'])
    return rows[data['user_id']]


def remove_member(db, actor, target, user_id):
    rows = _members(db, target)
    desired = {uid: row.role for uid, row in rows.items() if uid != user_id}
    _apply_members(db, actor, target, rows, desired, single_user=user_id)


def set_project_managers(db, actor, project, manager_ids):
    if (not isinstance(manager_ids, list) or not 1 <= len(manager_ids) <= 100
            or any(not isinstance(uid, str) or not uid for uid in manager_ids)):
        raise AppError('VALIDATION_ERROR', '项目至少需要一位负责人，最多100位')
    rows = _members(db, project)
    desired = dict.fromkeys(rows, 'member')
    desired.update(dict.fromkeys(manager_ids, 'manager'))
    _apply_members(db, actor, project, rows, desired)
    db.add(AuditEvent(actor_id=actor.id, action='project.managers.configure',
                      details={'project_id': project.id, 'manager_ids': sorted(set(manager_ids))}))
