"""仅供组织管理员通过 Web 确认的离职清单。"""
import hashlib
import json
from collections import Counter

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, ForeignKey, JSON, String, func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from task_center import identity, organization, handoff, codex_relay, review_rounds
from task_center.feature01 import Subscription
from task_center.records03 import Rule
from task_center.core.database import Base, get_db
from task_center.core.errors import AppError
from task_center.core.security import Principal, get_principal, principal_for_user
from task_center.devices import Device, RunRequest
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease, IdempotencyRecord
from task_center.integrations.activity_store import Source
from task_center.integrations.records import MailAccount, Notification, ReportSubscription
from task_center.models import (AuditEvent, Delivery, Project, ProjectMember, Task, TaskCollaborator,
                                TaskOwner, Team, TeamMember, User, WebSession, now)
from task_center.oauth_models import OAuthGrant
from task_center.services import TaskService, recycled
from task_center.workbench_models import CodexRelay, TaskIntent

router = APIRouter(prefix='/api/v1/offboarding', tags=['离职与接替'])


class Receipt(Base):
    __tablename__ = 'offboarding_receipts'
    actor_id = Column(String, ForeignKey('users.id'), primary_key=True)
    request_id = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    digest = Column(String, nullable=False)
    result = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False, default=now)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _admin(db, actor, uid):
    current = db.get(User, actor.id, populate_existing=True)
    if (actor.agent_id or actor.role != 'admin' or not current or current.role != 'admin'
            or current.must_change_password or not current.active):
        raise AppError('FORBIDDEN', '仅组织管理员可查看离职清单', 403)
    if actor.id == uid:
        raise AppError('FORBIDDEN', '不能办理本人离职', 403)
    user = db.get(User, uid)
    if not user:
        raise AppError('NOT_FOUND', '成员不存在', 404)
    return user


def _resources(db, user):
    uid = user.id
    keys = select(AgentCredential.id).where(or_(AgentCredential.user_id == uid, AgentCredential.created_by == uid))
    device_ids = select(Device.id).where(Device.credential_id.in_(keys))
    def rows(model, where):
        return list(db.scalars(select(model).where(where).order_by(*model.__table__.primary_key.columns)))

    def linked(model):
        return or_(model.user_id == uid, model.credential_id.in_(keys))

    accounts = rows(MailAccount, MailAccount.owner_id == uid)
    mail = (user.email or '').lower()
    subs = [s for s in rows(ReportSubscription, ReportSubscription.enabled.is_(True))
            if s.owner_id == uid or uid in (s.subject_user_ids or []) or
            (mail and mail in {addr.lower() for addr in s.recipients or []})]
    matches = [Notification.recipient_user_id == uid, Notification.account_id.in_([m.id for m in accounts]),
               Notification.subscription_id.in_([s.id for s in subs])]
    if mail:
        matches.append(func.lower(Notification.recipient) == mail)
    return {
        'oauth': rows(OAuthGrant, linked(OAuthGrant)),
        'intents': rows(TaskIntent, linked(TaskIntent) & TaskIntent.consumed_at.is_(None)),
        'relays': rows(CodexRelay, linked(CodexRelay) & CodexRelay.state.in_((*codex_relay.LIVE, 'pending'))),
        'sources': rows(Source, (Source.owner == uid) & Source.enabled),
        'sessions': rows(WebSession, WebSession.user_id == uid),
        'delegated': rows(AgentCredential, (AgentCredential.user_id != uid) &
                          (AgentCredential.created_by == uid) & AgentCredential.active),
        'credentials': rows(AgentCredential, (AgentCredential.user_id == uid) & AgentCredential.active),
        'devices': rows(Device, Device.credential_id.in_(keys) & or_(Device.enabled, ~Device.paused)),
        'leases': rows(TaskLease, TaskLease.active & or_(TaskLease.assignee_id == uid, TaskLease.credential_id.in_(keys))),
        'dispatches': rows(RunRequest, or_(RunRequest.user_id == uid, RunRequest.device_id.in_(device_ids)) & RunRequest.status.in_(['pending', 'failed'])),
        'accounts': [m for m in accounts if m.status != 'disabled'],
        'subscriptions': subs,
        'integrations': rows(Subscription, Subscription.credential_id.in_(keys)),
        'rules': rows(Rule, (Rule.owner == uid) & Rule.enabled),
        'notifications': rows(Notification, or_(*matches) & Notification.status.in_(['pending','retry','sending','preview'])),
        'projects': rows(ProjectMember, ProjectMember.user_id == uid),
        'teams': rows(TeamMember, TeamMember.user_id == uid),
    }


def _changes(task, uid, replacement, owners, collaborators):
    values = {}
    for field in ('assignee_id', 'acceptor_id'):
        if getattr(task, field) == uid:
            values[field] = replacement
    for key, ids in (('owner_ids', owners), ('collaborator_ids', collaborators)):
        if uid in ids:
            values[key] = sorted((ids - {uid}) | {replacement})
    return values


def _relations(db, task_id):
    return tuple(set(db.scalars(select(m.user_id).filter_by(task_id=task_id))) for m in (TaskOwner, TaskCollaborator))


def _items(db, actor, uid):
    related = [Task.assignee_id == uid, Task.acceptor_id == uid]
    related.extend(Task.id.in_(select(m.task_id).where(m.user_id == uid)) for m in (TaskOwner, TaskCollaborator))
    service = TaskService(db, actor)
    tasks = select(Task).where(or_(*related), Task.status.not_in(['accepted', 'cancelled'])).order_by(Task.id)
    for task in db.scalars(tasks):
        if recycled(task) or not service.can_access(task, write=True):
            continue
        owners, helpers = _relations(db, task.id)
        eligible = select(User.id).join(ProjectMember).where(
            ProjectMember.project_id == task.project_id, User.active, User.role != 'viewer', User.id != uid)
        recipients = []
        for person in db.scalars(eligible.order_by(User.id)):
            values = _changes(task, uid, person, owners, helpers)
            executors = {values.get('assignee_id', task.assignee_id), *values.get('collaborator_ids', helpers)}
            reviewer = values.get('acceptor_id', task.acceptor_id)
            if reviewer and reviewer in executors:
                continue
            recipients.append(person)
        yield dict(id=task.id, number=task.number, title=task.title, status=task.status, version=task.version,
                   roles=sorted(_changes(task, uid, '', owners, helpers)),
                   delivery_version=db.scalar(select(func.max(Delivery.version)).where(Delivery.task_id == task.id)),
                   candidates=recipients)


def _impact(resources, tasks):
    """Preview references apply only within this confirmation, never expose stored identifiers."""
    numbers = {t['id']: t['number'] for t in tasks}
    grants = resources['credentials'] + resources['delegated']
    grant_refs = {key.id: i for i, key in enumerate(grants, 1)}
    devices = {d.id: i for i, d in enumerate(resources['devices'], 1)}
    senders = {a.id: i for i, a in enumerate(resources['accounts'], 1)}
    mail = Counter((n.status, senders.get(n.account_id), numbers.get(n.task_id))
                   for n in resources['notifications'])

    def device_mode(d):
        if not d.enabled:
            return 'disabled'
        if d.paused:
            return 'paused'
        return d.mode if d.mode in ('automatic', 'directed', 'interactive') else 'unknown'

    # Device names, build strings and mail content can contain local paths or personal data.
    # Use a closed vocabulary and link only to tasks that already passed the transfer check.
    return dict(
        credentials=[dict(project_count=len(k.project_ids or []), delegated=i >= len(resources['credentials']),
                          expires_at=k.expires_at) for i, k in enumerate(grants)],
        devices=[dict(client=d.client if d.client in ('codex', 'claude', 'cursor', 'codebuddy') else 'other',
                      mode=device_mode(d), credential=grant_refs.get(d.credential_id)) for d in resources['devices']],
        leases=[dict(task_number=numbers.get(l.task_id), credential=grant_refs.get(l.credential_id),
                     expires_at=l.expires_at) for l in resources['leases']],
        dispatches=[dict(task_number=numbers.get(r.task_id), status=r.status, device=devices.get(r.device_id),
                         expires_at=r.expires_at) for r in resources['dispatches']],
        relays=[dict(task_number=numbers.get(r.task_id), device=devices.get(r.device_id),
                     status=r.state, expires_at=r.expires_at) for r in resources['relays']],
        accounts=[dict(verified=bool(a.verified_at)) for a in resources['accounts']],
        subscriptions=[dict(cadence=s.cadence if s.cadence in ('daily', 'weekly', 'monthly') else 'other',
                            team=s.report_type == 'team', recipients=len(s.recipients or []))
                       for s in resources['subscriptions']],
        notifications=[dict(status=status, sender=sender, task_number=number, count=count)
                       for (status, sender, number), count in mail.items()],
    )


def _plan(db, actor, user, resources):
    uid = user.id
    service = TaskService(db, principal_for_user(user))
    projects = list(db.scalars(service._visible_projects_query().order_by(Project.id)))
    tasks = list(_items(db, actor, uid))
    blockers = [dict(kind='handoff', name=t['number']) for t in tasks if handoff.pending(db, t['id'])]
    for membership in resources['projects']:
        remaining = select(ProjectMember.id).join(User).where(
            ProjectMember.project_id == membership.project_id, ProjectMember.user_id != uid,
            ProjectMember.role == 'manager', User.active, User.role != 'viewer')
        if not db.scalar(remaining):
            blockers.append(dict(kind='project', name=db.get(Project, membership.project_id).name))
    for team in db.scalars(select(Team).where(Team.manager_id == uid).order_by(Team.id)):
        blockers.append(dict(kind='team', name=team.name))
    data = dict(user_id=uid, name=user.name, active=user.active, role=user.role,
                counts={key:len(rows) for key, rows in resources.items()},
                projects=[dict(id=p.id, name=p.name, role=next(
                    (m.role for m in resources['projects'] if m.project_id == p.id), None)) for p in projects],
                tasks=tasks, blockers=blockers, impact=_impact(resources, tasks),
                in_flight=sum(n.status == 'sending' for n in resources['notifications']))
    # Bind the confirmation to actual resources, not just counts. Never expose hashes or mail addresses.
    fingerprint = {key:[row.__mapper__.primary_key_from_instance(row) for row in rows]
                   for key, rows in resources.items()}
    fingerprint['device_states'] = [(d.enabled, d.paused, d.mode) for d in resources['devices']]
    fingerprint['relay_states'] = [(r.state, r.version, r.lease_id, r.handoff_id, r.expires_at)
                                    for r in resources['relays']]
    grants = [(key.id,key.scopes,key.project_ids,key.task_types,key.expires_at) for key in resources['credentials'] + resources['delegated']]
    schedule = [(s.id,s.owner_id,s.recipients,s.subject_user_ids) for s in resources['subscriptions']]
    rules = [(r.id,r.version) for r in resources['rules']]
    leases = [(l.id,l.task_id,l.version) for l in resources['leases']]
    data['preview_version'] = _digest([actor.id, data, fingerprint, grants, user.email, schedule, rules, leases])
    return data


def preview_offboarding(db, actor, user_id):
    user = _admin(db, actor, user_id)
    return _plan(db, actor, user, _resources(db, user))


def _revoke(db, user, resources):
    uid = user.id
    user.active = user.available = user.email_verified = False
    # Even if a membership remains pending, newly issued credentials must fail closed.
    user.must_change_password = True
    user.role = 'member'
    identity.revoke_credentials(db, uid)
    for key in resources['delegated']:
        key.active = False
    keys = select(AgentCredential.id).where(or_(AgentCredential.user_id == uid, AgentCredential.created_by == uid))
    db.query(OAuthGrant).filter(or_(OAuthGrant.user_id == uid, OAuthGrant.credential_id.in_(keys))).delete(synchronize_session=False)
    db.query(TaskIntent).filter(or_(TaskIntent.user_id == uid, TaskIntent.credential_id.in_(keys))).delete(synchronize_session=False)
    db.query(IdempotencyRecord).filter(IdempotencyRecord.credential_id.in_(keys)).delete(synchronize_session=False)
    # Administrator action is recorded under the administrator, not the departing member.
    for relay in resources['relays']:
        relay.state = 'revoked'
    for lease in resources['leases']:
        lease.active = False
    for device in resources['devices']:
        device.enabled, device.paused = False, True
    for job in resources['dispatches']:
        job.status, job.reason = 'cancelled', '成员离职'
    for source in resources['sources']:
        source.enabled = False
    for account in resources['accounts']:
        account.status = 'disabled'
    for integration in resources['integrations']:
        db.delete(integration)
    for rule in resources['rules']:
        rule.enabled = False
        rule.version += 1
    for sub in resources['subscriptions']:
        sub.enabled, sub.status = False, 'disabled'
    for note in resources['notifications']:
        note.status, note.next_attempt_at, note.locked_until = 'cancelled', None, None
    db.flush()
    db.expire_all()


class TransferService(TaskService):
    """专用管理员操作。通用编辑不允许修改已发布协作者或验收人。"""
    def replace(self, item, uid, replacement):
        task = self._load(item['id'], write=True)
        if self.actor.agent_id or self.actor.role != 'admin' or not self.manages(task):
            raise AppError('FORBIDDEN', '无接替权限', 403)
        if task.status in ('accepted', 'cancelled') or recycled(task):
            raise AppError('INVALID_TRANSITION', '任务已关闭', 409)
        lease = self.db.scalar(select(TaskLease).filter_by(task_id=task.id, active=True))
        if lease:
            raise AppError('LEASE_CONFLICT', '请先交接现有执行租约', 409)
        values = _changes(task, uid, replacement, *_relations(self.db, task.id))
        self._members(task, values, editing=True)
        relations = {k:values.pop(k) for k in ('owner_ids','collaborator_ids') if k in values}
        values.update(ai_execution_confirmed=False, ai_confirmed_by=None, ai_confirmed_at=None)
        self._mutate(task, item['version'], values)
        self._relations(task, relations)
        self._event(task, 'offboarding', dict(previous_user_id=uid, replacement_id=replacement, roles=item['roles']))


def _transfer(db, actor, uid, item, replacement):
    TransferService(db, actor).replace(item, uid, replacement)
    if item['status'] == 'pending_review':
        # 和单项接替共用保存点，失败回滚时不可唤醒邮件或改变已读。
        review_rounds.refresh(db, {item['id']})


def confirm_offboarding(db, actor, user_id, request_id, preview_version, replacements):
    TaskService(db, actor).write_lock()
    user = _admin(db, actor, user_id)
    digest = _digest([user_id, preview_version, replacements])
    receipt = db.get(Receipt, (actor.id, request_id))
    if receipt:
        if receipt.digest != digest:
            raise AppError('IDEMPOTENCY_CONFLICT', '请求编号已用于其他操作', 409)
        return receipt.result
    resources = _resources(db, user)
    plan = _plan(db, actor, user, resources)
    if plan['preview_version'] != preview_version:
        raise AppError('VERSION_CONFLICT', '清单已变化，请重新预览', 409)
    tasks = plan['tasks']
    if plan['blockers'] or set(replacements) != {task['id'] for task in tasks} or any(
        replacements[t['id']] not in t['candidates'] for t in tasks
    ):
        raise AppError('VALIDATION_ERROR', '请先移交主管职责并选择有效接替人')
    steps = ['access', *[t['id'] for t in tasks], 'memberships', 'verify']
    result = dict(status='complete', completed=[], pending=[], in_flight=plan['in_flight'])
    try:
        with db.begin_nested():
            # 撤销访问会重置原角色，旧交付须先按变更前的办理条件承接提醒。
            pending = [t['id'] for t in tasks if t['status'] == 'pending_review']
            if pending:
                review_rounds.watch(db, Task.id.in_(pending))
            _revoke(db, user, resources)
        result['completed'].append('access')
        for item in tasks:
            with db.begin_nested():
                _transfer(db, actor, user_id, item, replacements[item['id']])
            result['completed'].append(item['id'])
        with db.begin_nested():
            for key, model, column in (('projects', Project, 'project_id'), ('teams', Team, 'team_id')):
                for membership in resources[key]:
                    organization.remove_member(db, actor, db.get(model, getattr(membership,column)), user_id)
        result['completed'].append('memberships')
        with db.begin_nested():
            db.expire_all()
            if user.active or any(_resources(db, user).values()) or any(_items(db, actor, user_id)):
                raise AppError('OFFBOARDING_INCOMPLETE', '复查发现未处理的授权或任务，请重新预览', 409)
        result['completed'].append('verify')
    except (AppError, SQLAlchemyError) as exc:
        result.update(status='retry', pending=steps[len(result['completed']):],
                      error=exc.code if isinstance(exc, AppError) else 'DATABASE_ERROR')
    db.add(Receipt(actor_id=actor.id, request_id=request_id, user_id=user_id, digest=digest, result=result))
    db.add(AuditEvent(actor_id=actor.id, action='user.offboarding', details={
        'user_id':user_id, 'status':result['status'], 'completed':len(result['completed']),
        'pending':len(result['pending']), 'counts':plan['counts']}))
    db.commit()
    return result


class Confirmation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    request_id: str = Field(min_length=1, max_length=128)
    preview_version: str = Field(pattern='^[a-f0-9]{64}$')
    replacements: dict[str, str]


@router.get('/{user_id}')
def preview(user_id: str, db=Depends(get_db), actor=Depends(get_principal)):
    plan = preview_offboarding(db, actor, user_id)
    history = select(Receipt).where(Receipt.user_id == user_id).order_by(Receipt.created_at.desc()).limit(10)
    plan['history'] = [dict(at=row.created_at, actor_id=row.actor_id, **row.result) for row in db.scalars(history)]
    return plan


@router.post('/{user_id}/confirm')
def confirm(user_id: str, data: Confirmation, db=Depends(get_db), actor=Depends(get_principal)):
    return confirm_offboarding(db, actor, user_id, **data.model_dump())


@router.get('/{user_id}/permissions/{role}')
def permissions(user_id: str, role: str, db=Depends(get_db), actor=Depends(get_principal)):
    user = _admin(db, actor, user_id)
    if role not in ('viewer', 'member', 'manager', 'admin'):
        raise AppError('VALIDATION_ERROR', '角色无效')
    service = TaskService(db, Principal(user.id, role, user.name))
    projects = {p.id:dict(name=p.name, tasks=0, manages=service.manages_drafts(Task(project_id=p.id)))
                for p in db.scalars(service._visible_projects_query().order_by(Project.id))}
    with service.task_list_scope(statistics=True) as rows:
        for row in rows:
            projects[row['project_id']]['tasks'] += 1
    return dict(role=role, projects=list(projects.values()))
