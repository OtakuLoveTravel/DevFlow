"""Personal workbench projections and browser-confirmed, version-bound actions."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
from typing import Literal, NamedTuple

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from task_center import codex_relay, devices, handoff
from task_center.workspace import busy_code_tasks
from task_center.agent_subscription import public_base
from task_center.automation import subscription_overview
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, principal_for_user, Principal
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import (_credential_projects, credential_expired, _execute, lease_is_current, tool_visible,
                                                  validate_arguments,
                                                  validate_request_id)
from task_center.models import (AuditEvent, Availability, TaskEvent, Customer, Delivery, ProjectCustomer, ProjectMember, ProjectTeam, Task, TaskReview, Team,
                                User, now)
from task_center.services import TaskService, recycled, serialize
from task_center.task_types import TASK_TYPES
from task_center.workbench_models import CodexRelay, TaskIntent

router = APIRouter(prefix='/api/v1/workbench', tags=['个人任务工作台'])
REVIEW = ('accept', 'reject', 'return_accepted')
PHASES = {
    'execute': ('ready','missing','claimed','running','blocked','review','peer'),
    'created': ('draft','todo','in_progress','paused','pending_review','accepted','cancelled'),
    'review': ('review','coordination','completed'),
}


def form_options(db, credential, actor, project_id):
    if project_id not in actor.project_ids:
        raise AppError('FORBIDDEN','无权访问该项目',403)

    def options(model, relation, column):
        query = select(model.id, model.name).join(relation, model.id == column).where(
            relation.project_id == project_id).order_by(model.name, model.id)
        if model is User:
            query = query.where(User.role != 'viewer')
        return [dict(id=i,name=n) for i,n in db.execute(query)]

    members=options(User, ProjectMember, ProjectMember.user_id)
    earliest=(datetime.now(timezone.utc).date()-timedelta(days=1)).isoformat()
    periods=select(Availability.user_id, Availability.kind, Availability.start_date, Availability.end_date).where(
        Availability.user_id.in_([m['id'] for m in members]), Availability.end_date>=earliest
    ).order_by(Availability.start_date, Availability.end_date)
    return dict(project_id=project_id, customers=options(Customer, ProjectCustomer, ProjectCustomer.customer_id),
                teams=options(Team, ProjectTeam, ProjectTeam.team_id),
                members=members, leave_periods=[dict(row) for row in db.execute(periods).mappings()],
                types=[dict(id=k,name=v) for k,v in TASK_TYPES.items()
                       if not credential.task_types or k in credential.task_types])


def _executor(row, uid):
    return row['assignee_id'] == uid or uid in row['collaborator_ids']


def _reviewer(row, uid):
    return row['acceptor_id'] == uid or uid in row['owner_ids']


def _actions(row, uid):
    """Intents are narrower than the human task detail page, even for an admin key."""
    actions = set(row['allowed_actions'])
    if row['created_by'] == uid and 'publish' in actions:
        yield 'publish'
    if _executor(row, uid) and 'set_ai_execution' in actions and row['status'] != 'draft':
        if row['ai_execution_confirmed']:
            yield 'revoke'
        elif row['status'] in ('todo','in_progress') and row['agent_execution_reason'] == 'ai_confirmation_required':
            yield 'authorize'
    if _reviewer(row, uid):
        for action in REVIEW:
            if action not in actions or (action=='accept' and row.get('requires_attribution_review')):
                continue
            # Mirror TaskService.action for historical imports without a Delivery.
            # The service always makes the final decision when the user confirms.
            historical = (bool(row['source_batch_id']) and (row['source_status'] or '').startswith('开发完成')
                          if action == 'accept' else bool(row['source_status']))
            if row['delivery_count'] or action == 'return_accepted' or historical:
                yield action


def _page_deliveries(db, page, uid, credential):
    """Batch only TaskService-authorized page rows. Scope-less review handles exclude all prose."""
    readable = set()
    handles = set()
    for row, _ in page:
        if not row['delivery_count']:
            continue
        if not credential or ('tasks:read' in credential.scopes and
                              ('tasks:manage' in credential.scopes or
                               (_executor(row,uid) and row['agent_executable']))):
            readable.add(row['id'])
        elif _reviewer(row,uid):
            handles.add(row['id'])
    by_task = defaultdict(list)
    latest = {}
    if handles:
        versions = select(Delivery.task_id,func.max(Delivery.version).label('version')).where(
            Delivery.task_id.in_(handles)).group_by(Delivery.task_id).subquery()
        latest = dict(db.execute(select(Delivery.task_id, Delivery.id).join(
            versions,(Delivery.task_id == versions.c.task_id) & (Delivery.version == versions.c.version))).all())
    if readable:
        reviews = defaultdict(list)
        for review in db.scalars(select(TaskReview).where(TaskReview.task_id.in_(readable)).order_by(
                TaskReview.created_at, TaskReview.result != 'accept', TaskReview.id)):
            data = serialize(review)
            if credential:
                data = {k:data[k] for k in ('result','reason','created_at')}
            reviews[review.task_id,review.delivery_id].append(data)
        newer_files = {}
        for delivery in db.scalars(select(Delivery).where(Delivery.task_id.in_(readable)).order_by(
                Delivery.version.desc())):
            data = serialize(delivery)
            if credential:
                keys = ('id','version','created_at','summary','test_evidence','delivery_review','delivery_review_hints')
                data = {k:data[k] for k in keys}
                # Compare server-side. A dashboard grant does not grant download access.
                files, links = delivery.file_ids or [], delivery.links or []
                data.update(file_count=len(files), link_count=len(links))
                if delivery.task_id in newer_files:
                    later_files, later_links = newer_files[delivery.task_id]
                    by_task[delivery.task_id][-1].update(attachments_changed=files != later_files,
                                                        links_changed=links != later_links)
                newer_files[delivery.task_id] = (files, links)
            data['reviews'] = reviews[delivery.task_id,delivery.id]
            by_task[delivery.task_id].append(data)
            latest.setdefault(delivery.task_id,delivery.id)
    return by_task,latest


def _blocked_dependencies(db, ids):
    from task_center.dependency_rules import blocked_dependencies
    return blocked_dependencies(db, ids)


def _codex_prompt_tasks(db, human, page, stages):
    """仅提示可复制启动词。设备离线不影响复制，真正发起时仍须重新校验。"""
    from task_center.execution_records import Handoff

    candidates = {row['id']:row for row,phase in page
                  if phase in ('ready','missing') and row['status'] in ('todo','in_progress')
                  and _executor(row,human.id)
                  and (row['agent_executable'] or row['agent_execution_reason']=='ai_confirmation_required')
                  and 'set_ai_execution' in row['allowed_actions']
                  and not stages[row['id']]['blocked_reason'] and not stages[row['id']]['lease_expires_at']}
    if not candidates:
        return set()
    user = db.get(User,human.id)
    if not user or not user.active or user.must_change_password or user.role == 'viewer':
        return set()
    eligible = set()
    for key, device in db.execute(select(AgentCredential,devices.Device).join(devices.Device).where(
            AgentCredential.user_id == human.id, AgentCredential.active, devices.Device.client == 'codex',
            ~devices.Device.paused, ~devices.Device.enabled)):
        if device.capabilities != ['workbench'] or not codex_relay.paired(key) or credential_expired(key):
            continue
        projects = _credential_projects(db,key,user)
        eligible.update(ident for ident,row in candidates.items() if row['project_id'] in projects
                        and (not key.task_types or row['type'] in key.task_types))
    if not eligible:
        return set()
    # 预约和交接可能来自同一任务的其他协作者，不能只检查本人的记录。
    blocked = _blocked_dependencies(db,eligible)
    blocked.update(db.scalars(devices.effective_reservations(devices.RunRequest.task_id).where(
        devices.RunRequest.task_id.in_(eligible))))
    blocked.update(db.scalars(select(Handoff.task_id).where(
        Handoff.task_id.in_(eligible), Handoff.state.in_(['ready','frozen']))))
    # 执行、冻结和接手阶段已分别由任务租约、交接记录覆盖，额外检查尚未领取的授权。
    for relay,key in db.execute(select(CodexRelay,AgentCredential)
            .join(AgentCredential,AgentCredential.id==CodexRelay.credential_id)
            .join(devices.Device,devices.Device.id==CodexRelay.device_id)
            .where(CodexRelay.task_id.in_(eligible), CodexRelay.state=='authorized',
                   CodexRelay.expires_at>now(), AgentCredential.active, ~devices.Device.paused,
                   devices.Device.credential_id==AgentCredential.id)):
        row = candidates[relay.task_id]
        if (relay.version==row['version'] and relay.project_id==row['project_id']
                and codex_relay.paired(key) and not credential_expired(key)):
            blocked.add(relay.task_id)
    return eligible - blocked


def _interactive_page(db, credential, page, stages):
    """Reuse the human dashboard's live lease projection, checking ownership by key, not just user."""
    if not credential or 'workbench:execute' not in credential.scopes or not page:
        return {}
    try:
        devices.check_interactive_device(db, credential)
    except AppError:
        return {}
    ids = [row['id'] for row,_ in page]
    reserved = set(db.scalars(devices.effective_reservations(devices.RunRequest.task_id).where(
        devices.RunRequest.task_id.in_(ids))))
    blocked = _blocked_dependencies(db, ids)
    direct = tool_visible('claim_task_direct', credential)
    busy = busy_code_tasks(db, credential.user_id, [r['id'] for r, _ in page
                           if r['type'] in ('development','bug') and r['status'] in ('todo','in_progress')])
    from task_center.execution_records import Handoff
    transfers = {r.task_id:r for r in db.execute(select(
        Handoff.task_id, Handoff.state, Handoff.user_id, Handoff.version
    ).where(Handoff.task_id.in_(ids), Handoff.state.in_(('ready','frozen'))))}
    owned = set(db.scalars(select(TaskLease.task_id).where(TaskLease.task_id.in_(ids), TaskLease.active,
                                                          TaskLease.credential_id == credential.id)))
    result = {}
    for row,phase in page:
        ident = row['id']
        stage = stages[ident]
        if not row['agent_executable'] or row['status'] not in ('todo','in_progress') or phase == 'peer':
            continue
        transfer = transfers.get(ident)
        if transfer and (transfer.state != 'ready' or transfer.user_id != credential.user_id
                         or transfer.version != row['version'] or stage['lease_expires_at']):
            continue
        if stage['lease_expires_at']:
            if ident in owned:
                actions = ['update_progress','submit_result','renew_claim','release_claim']
                if direct:
                    actions.append('submit_results_batch')
                result[ident] = (actions,stage['lease_expires_at'])
        elif not stage['blocked_reason'] and ident not in reserved and ident not in blocked:
            actions = [] if ident in busy else ['resume_here' if transfer else 'start_here']
            if direct and not transfer:
                if ident not in busy:
                    actions.append('claim_task_direct')
                actions.append('submit_results_batch')
            result[ident] = (actions, None)
    return result


def _relay_receipts(db, actor, key, args):
    """与待办分开取数，送验或验收后仍能看到本人本设备的接力回执。"""
    from task_center.models import TaskCollaborator
    from sqlalchemy import or_
    project_ids = [args['project_id']] if args.get('project_id') else actor.project_ids
    # 当前执行归属、范围及可见性仍须成立。不要根据旧授权放宽 get_task / get_handoff。
    query = select(CodexRelay, Task).join(Task, Task.id == CodexRelay.task_id).where(
        CodexRelay.credential_id == key.id, CodexRelay.user_id == actor.id, CodexRelay.state != 'pending',
        Task.project_id == CodexRelay.project_id, Task.project_id.in_(project_ids),
        Task.status != 'draft', or_(Task.assignee_id == actor.id, Task.id.in_(
            select(TaskCollaborator.task_id).where(TaskCollaborator.user_id == actor.id))))
    if key.task_types:
        query = query.where(Task.type.in_(key.task_types))
    if args.get('team_id'):
        query = query.where(Task.owner_team_id == args['team_id'])
    if args.get('customer_id'):
        query = query.where(Task.customer_id == args['customer_id'])
    if args.get('q'):
        query = query.where(or_(Task.number.contains(args['q'],autoescape=True),
                                Task.title.contains(args['q'],autoescape=True)))
    service = TaskService(db, actor)
    recent = {}
    for row, task in db.execute(query.order_by(CodexRelay.created_at.desc(), CodexRelay.id.desc())):
        if task.id in recent or recycled(task) or not service.can_access(task):
            continue
        recent[task.id] = dict(codex_relay.receipt(db, row, task), number=task.number, title=task.title)
        if len(recent) >= 20:
            break
    if recent:
        latest = dict(db.execute(select(Delivery.task_id,func.max(Delivery.version)).where(
            Delivery.task_id.in_(recent)).group_by(Delivery.task_id)).all())
        for task_id, item in recent.items():
            item['latest_delivery_version'] = latest.get(task_id)
    return list(recent.values())


class _Worklist(NamedTuple):
    human: Principal
    rows: list[tuple[dict, str]]
    stages: dict
    relays: dict
    signals: dict


def _visible_work(db, actor, view, args, credential) -> _Worklist | None:
    """工作台和今日计划共用本人、项目、任务类型、验收权限及执行状态判断。"""
    human = principal_for_user(db.get(User,actor.id)) if credential else actor
    service = TaskService(db, human)
    projects = set(actor.project_ids if credential else (p['id'] for p in service.get_visible_projects()))
    pid = args.get('project_id')
    if pid and pid not in projects:
        raise AppError('FORBIDDEN','无权访问该项目',403)
    if not projects:
        return None
    filters = dict(task_scope='related', project_id=pid or list(projects), customer_id=args.get('customer_id'),
                   team_id=args.get('team_id'), q=args.get('q'), type=credential.task_types if credential else None)
    stages = {}
    if view == 'execute':
        filters.update(assignee_id=human.id, status=['todo','in_progress','paused','pending_review'])
        stages = {t['id']:t for t in subscription_overview(
            db, human, pid, filters['customer_id'], filters['team_id'], project_ids=projects, stages_only=True)['tasks']}
    if view == 'review':
        filters.update(status=['pending_review','accepted'])
    running_relays = {}
    signals = {}
    if view == 'execute':
        for relay in db.scalars(select(CodexRelay).where(
                CodexRelay.user_id == human.id, CodexRelay.task_id.in_(stages),
                CodexRelay.state.in_(codex_relay.LIVE), CodexRelay.expires_at > now())):
            if codex_relay.state(db,relay) in codex_relay.LIVE:
                running_relays[relay.task_id] = relay
                if relay.state == 'running':
                    signals[relay.task_id] = codex_relay.execution_signal(db,relay)
    rows = []
    for row in service.list_tasks(filters):
        if view == 'created' and row['created_by'] != human.id:
            continue
        if view == 'review':
            if not _reviewer(row,human.id) or not set(row['allowed_actions']).intersection(REVIEW):
                continue
            if row['status']=='pending_review' and row['project_status']=='paused':
                continue
            group = ('completed' if row['status']=='accepted' else
                     'coordination' if row.get('needs_coordination') else 'review')
        elif view == 'execute':
            if row['id'] not in stages:
                continue
            group = stages[row['id']]['phase']
            if row['id'] in running_relays and group not in ('blocked','peer'):
                group = 'running' if signals.get(row['id'],{}).get('execution_phase') == 'running' else 'claimed'
            elif group == 'handoff':
                group = 'blocked'  # Existing MCP clients only understand the stable phase list.
        else:
            group = row['status']
        rows.append((row,group))
    rows.sort(key=lambda item:(item[0]['updated_at'] or '', item[0]['id']),reverse=True)
    return _Worklist(human, rows, stages, running_relays, signals)


def plan_rows(db, actor, view, credential=None):
    # 计划需要完整清单。一次筛选后直接读取，不重复分页、组装卡片或查询每版交付。
    work = _visible_work(db, actor, view, {}, credential)
    if work is None:
        return
    for row, phase in work.rows:
        item = {k: row[k] for k in ('id', 'number', 'title', 'status', 'version', 'due_date')}
        item.update(phase=phase, project=row['project_name'])
        if row.get('delivery_count'):
            item['delivery_count'] = row['delivery_count']
        if not credential and row['status']=='pending_review':
            item.update(acceptor_id=row.get('acceptor_id'), latest_delivery_at=row.get('latest_delivery_at'))
            # 同时是执行人和验收人时，个人计划优先取验收行。不能丢掉旧轮次的阻塞条件。
            if view == 'review':
                for key in ('dependency_blocked','stage_stale','needs_coordination'):
                    if row.get(key):
                        item[key] = True
        if work.stages.get(row['id'],{}).get('handling')=='personal':
            item['handling']='personal'
        if not credential and view=='execute':
            if 'submit_own' in row['allowed_actions']:
                item['can_submit_own']=True
                if 'start' in row['allowed_actions']:
                    item['can_start']=True
            for key in ('blocked_reason','blocked_until','dependency_blocked','stage_stale','execution_reserved','returned_for_changes'):
                if row.get(key):
                    item[key]=row[key]
        if row['project_status'] == 'paused':
            item['project_status'] = 'paused'
        elif (not credential and view == 'execute' and row['status'] in ('todo', 'in_progress')
              and phase != 'peer' and row['id'] not in work.relays
              and not item.get('execution_reserved') and not item.get('dependency_blocked')
              and not work.stages[row['id']].get('handoff_state') and 'progress' in row['allowed_actions']):
            item['can_progress'] = True
        if row['status']=='accepted' and not credential:
            item['review_confirmed'] = bool(row.get('accepted_at'))
        yield item, row.get('accepted_at') or row.get('completed_at')


def workbench(db, actor, args, credential=None, *, due_first=False):
    view = args.get('view','execute')
    phase = args.get('phase') or ('review' if view == 'review' else 'all')
    if phase != 'all' and phase not in PHASES[view]:
        raise AppError('VALIDATION_ERROR','当前视图不支持该筛选条件')
    work = _visible_work(db, actor, view, args, credential)
    if work is None:
        return dict(view=view, as_of=now(), counts=dict.fromkeys(
                    (k for k in ('all', *PHASES[view]) if k!='coordination' or phase==k), 0),
                    items=[], next_cursor=None)
    human, rows, stages, running_relays, signals = work
    # 桌面工作台按截止日取首页。同日沿用最近更新顺序，暂停和无期限任务不挤占近期工作。
    if due_first and not credential and view == 'execute':
        def deadline(item):
            row = item[0]
            if row['status'] == 'paused' or row['project_status'] == 'paused':
                return (2, '')
            return (0, row['due_date']) if row['due_date'] else (1, '')
        rows.sort(key=deadline)
    counts = Counter(group for _,group in rows)
    filtered = [(row,g) for row,g in rows if phase == 'all' or phase == g]
    cursor = args.get('cursor')
    start = 0
    if cursor:
        start = next((i+1 for i,(row,_) in enumerate(filtered) if row['id']==cursor),None)
        if start is None:
            raise AppError('VALIDATION_ERROR','分页游标已失效，请刷新列表')
    limit = args.get('limit',5 if credential else 20)
    items = []
    page = filtered[start:start+limit]
    interactive = _interactive_page(db,credential,page,stages) if view == 'execute' else {}
    dispatch_options = {}
    if credential and view == 'execute' and 'tasks:dispatch' in credential.scopes:
        candidates = [(row, phase != 'peer' and not stages[row['id']].get('handoff_state')
                       and not stages[row['id']]['lease_expires_at']) for row,phase in page]
        dispatch_options = devices.workbench_dispatch_options(db,credential,actor,candidates)
    prompts = _codex_prompt_tasks(db,human,page,stages) if view == 'execute' and not credential else None
    histories, latest = _page_deliveries(db,page,human.id,credential)
    for row,group in page:
        stage = stages.get(row['id'],{})
        history = histories[row['id']]
        delivery = history[0] if history else None
        delivery_id = latest.get(row['id'])
        actions = list(_actions(row,human.id)) if credential else row['allowed_actions']
        if credential and view == 'review':
            actions = [a for a in actions if a in REVIEW]
        item = {k:row[k] for k in ('id','number','title','type','project_id','customer_id','due_date',
                                   'status','progress','version','updated_at')}
        item.update(task_id=row['id'], project=row['project_name'], customer=row['customer_name'],
                    phase=group, confirmed=row['ai_execution_confirmed'], gaps=stage.get('gaps',[]),
                    last_report_at=(stage.get('last_report') or {}).get('created_at'),
                    delivery_version=delivery['version'] if delivery else None,
                    delivery_id=delivery_id, delivery=delivery, deliveries=history, allowed_actions=actions)
        if row.get('recorded_by_self'):
            item.update(recorded_by_self=True, completed_at=row['completed_at'])
        if stage.get('handling')=='personal':
            item.update(handling='personal', gaps=[])
        if stage.get('blocked_reason'):
            item['blocked_reason']=stage['blocked_reason']
        if prompts is not None:
            if due_first:
                item['project_status'] = row['project_status']
            item['codex_prompt_available'] = row['id'] in prompts
        relay = running_relays.get(row['id'])
        if relay:
            # 接力中的任务只允许已获得回执的会话写入，不能从普通卡片再次领取。
            item['relay'] = dict(state=relay.state,expires_at=relay.expires_at,**signals.get(row["id"],{}),
                                 remaining_handoffs=relay.max_handoffs+1-len(relay.sessions))
            item['gaps'] = []
            if credential:
                actions.clear()
        if not relay and stage.get('handoff_state'):
            item['handoff_state'] = stage['handoff_state']
        if not relay and row['id'] in dispatch_options:
            extra, item['dispatch_device_ids'] = dispatch_options[row['id']]
            actions.extend(extra)
        if not relay and row['id'] in interactive:
            extra, item['lease_expires_at'] = interactive[row['id']]
            actions.extend(extra)
        if row['return_reason'] and (not credential or (
                'tasks:read' in credential.scopes and _executor(row,human.id) and row['agent_executable'])):
            item['return_reason'] = row['return_reason']
        items.append(item)
    # 无待协调时保留旧插件的计数字段。显式筛选该项时仍返回 0。
    result = dict(view=view, as_of=now(), counts={'all':len(rows), **{k:counts[k] for k in PHASES[view]
                  if k!='coordination' or counts[k] or phase==k}},
                  items=items, next_cursor=items[-1]['id'] if start+limit<len(filtered) else None)
    if view == 'execute' and phase == 'all' and not cursor and credential and codex_relay.paired(credential):
        result['relay_receipts'] = _relay_receipts(db, actor, credential, args)
    return result


@router.get('')
def browser_workbench(view: Literal['execute','created','review']='execute', project_id: str|None=None,
                      due_first: bool=False,
                      customer_id: str|None=None, team_id: str|None=None, phase: str|None=None,
                      cursor: str|None=None, q: str=Query('',max_length=200), limit: int=Query(20,ge=1,le=100),
                      actor=Depends(get_principal), db=Depends(get_db)):
    return workbench(db,actor,dict(view=view,project_id=project_id,customer_id=customer_id,team_id=team_id,
                                   phase=phase,cursor=cursor,q=q,limit=limit), due_first=due_first)


def _hash(value):
    return sha256(value.encode()).hexdigest()


def _relay_hash(proof):
    return _hash(json.dumps(proof, sort_keys=True, separators=(',', ':')))


def _relay(db, intent, task):
    row = handoff.pending(db, task.id)
    handoff.require(row and row.user_id == intent.user_id and row.state == 'ready'
                    and row.version == task.version)
    proof = dict(handoff_id=row.id, commit=row.evidence['commit'], workspace_project_id=task.project_id, clean=True)
    handoff.require(hmac.compare_digest(intent.parameters_hash, _relay_hash(proof)))
    return row


def decision_context(db, key, actor, args):
    # 重试也须仍是本人负责的任务。版本和可用动作只在首次执行时检查。
    user = db.get(User, actor.id)
    task = db.get(Task, args['task_id'])
    if (not task or recycled(task) or task.project_id not in actor.project_ids
            or key.task_types and task.type not in key.task_types):
        raise AppError('FORBIDDEN', '任务不在授权范围内', 403)
    service = TaskService(db, principal_for_user(user))
    row = service.get_task(task.id)
    eligible = _reviewer if args['action'] == 'accept' else _executor
    if not eligible(row, actor.id):
        raise AppError('FORBIDDEN', '本人无权操作该任务', 403)
    return service, row


def apply_decision(db, key, actor, args, service, row):
    action = args['action']
    if row['version'] != args['expected_version']:
        raise AppError('VERSION_CONFLICT', '任务已更新，请刷新后重新操作', 409)
    if action not in _actions(row, actor.id):
        raise AppError('FORBIDDEN', '当前任务不允许此操作', 403)
    payload = {'expected_version': row['version']}
    if action == 'accept':
        if 'ai_instructions' in args or 'delivery_id' not in args:
            raise AppError('VALIDATION_ERROR', '请指定本次交付版本')
        history = service.list_deliveries(row['id'])
        if args['delivery_id'] != (history[0]['id'] if history else None):
            raise AppError('VERSION_CONFLICT', '交付已更新，请重新核对', 409)
        payload['delivery_id'] = args['delivery_id']
        operation = 'accept'
    elif action == 'authorize' and 'delivery_id' not in args:
        instructions = (args.get('ai_instructions') or '').strip() or row.get('ai_instructions')
        if not instructions:
            instructions = '请按当前任务描述、交付要求和验收标准完成「' + row['title'] + '」，记录验证结果并送验。'
        payload.update(ai_execution_confirmed=True, ai_instructions=instructions)
        operation = 'set_ai_execution'
    else:
        raise AppError('VALIDATION_ERROR', '不支持的直接操作参数')
    result = service.action(row['id'], operation, payload)
    receipt = dict(task_id=row['id'], action=action, status=result['status'], version=result['version'],
                   delivery_id=args.get('delivery_id'), ai_execution_confirmed=result['ai_execution_confirmed'])
    db.add(AuditEvent(actor_id=actor.id, action='agent.workbench.direct.' + action,
                      details={**receipt, 'agent_id':key.id, 'expected_version':row['version']}))
    return receipt


def _validate(db, intent, actor):
    if not intent or intent.user_id != actor.id:
        raise AppError('NOT_FOUND','未找到本人操作请求',404)
    if intent.consumed_at or intent.expires_at <= now():
        raise AppError('INTENT_CLOSED','操作已确认或已过期，请刷新任务',410)
    key = db.get(AgentCredential,intent.credential_id)
    task = db.get(Task,intent.task_id)
    user = db.get(User,actor.id,populate_existing=True)
    if (not user or not user.active or user.must_change_password or user.role=='viewer' or
            not key or key.user_id != actor.id or not key.active or credential_expired(key)
            or 'workbench:read' not in key.scopes or not task or recycled(task)
            or task.project_id not in _credential_projects(db,key,user)
            or key.task_types and task.type not in key.task_types):
        raise AppError('FORBIDDEN','项目或凭证授权已失效',403)
    if key.id.startswith('oauth_'):
        from task_center.agent_oauth import validate_grant
        validate_grant(db,key)
    service = TaskService(db,principal_for_user(user))
    row = service.get_task(task.id)
    if row['version'] != intent.expected_version:
        raise AppError('VERSION_CONFLICT','任务已更新，请刷新后重新操作',409)
    if intent.action == 'authorize_relay':
        codex_relay.validate_target(db,key,actor,task)
        # 创建票据时尚未写入接力记录。后续查看与消费必须仍绑定原任务、设备和凭证。
        relay = codex_relay.by_intent(db,intent)
        if relay:
            codex_relay.require(relay.user_id == actor.id and relay.credential_id == key.id
                                and relay.task_id == task.id and relay.project_id == task.project_id
                                and relay.version == intent.expected_version and relay.expires_at == intent.expires_at
                                and codex_relay.state(db,relay) == 'pending')
            codex_relay.check_device(db,key,relay.device_id)
        if 'set_ai_execution' not in row['allowed_actions']:
            raise AppError('FORBIDDEN','本人不能授权该任务',403)
    elif intent.action in ('start_here','resume_here'):
        codex_relay.guard_other_claims(db,task)
        if 'workbench:execute' not in key.scopes or not devices.EXECUTE.issubset(key.scopes):
            raise AppError('FORBIDDEN', '此连接未授权会话执行', 403)
        devices.check_interactive_device(db, key)
        devices.authorized_task(db, actor, key, task.id)
        if devices.reservation(db, task.id):
            raise AppError('RUN_RESERVED', '已有设备执行请求，请先取消', 409)
        if _blocked_dependencies(db,[task.id]):
            raise AppError('DEPENDENCY_BLOCKED','前置任务尚未验收',409)
        if lease_is_current(db,db.scalar(select(TaskLease).where(TaskLease.task_id==task.id)),task):
            raise AppError('LEASE_CONFLICT', '任务已有有效执行租约', 409)
        if intent.action == 'resume_here':
            _relay(db, intent, task)
        else:
            handoff.require(not handoff.pending(db, task.id))
    elif intent.action not in _actions(row,user.id):
        raise AppError('FORBIDDEN','当前任务不允许此操作',403)
    delivery = None
    if intent.action in REVIEW:
        history = service.list_deliveries(task.id)
        delivery = history[0] if history else None
        if (delivery['id'] if delivery else None) != intent.delivery_id:
            raise AppError('VERSION_CONFLICT','请核对最新交付版本',409)
    elif intent.delivery_id:
        raise AppError('VALIDATION_ERROR','当前操作不需要交付版本')
    return row, delivery


def create_intent(db, credential, actor, args, token):
    # Dedicated idempotency record avoids persisting the confirmation link in MCP replay JSON.
    request_id = validate_request_id(args['request_id'])
    request_hash = _hash(request_id)
    params = _hash(json.dumps(args,sort_keys=True,separators=(',',':')))
    if args['action'] == 'authorize_relay':
        if not args.get('workspace') or args.get('delivery_id') or 'handoff' in args:
            raise AppError('VALIDATION_ERROR','自动接力需要当前工作区和会话信息')
    elif 'workspace' in args:
        raise AppError('VALIDATION_ERROR','仅自动接力接受工作区信息')
    if args['action'] == 'resume_here':
        handoff.require(args.get('handoff') and not args.get('delivery_id'))
        params = _relay_hash(args['handoff'])
    elif 'handoff' in args:
        raise AppError('VALIDATION_ERROR','仅接力操作接受交接信息')
    ident = hmac.digest(token.encode(), ('intent:'+request_id).encode(), 'sha256').hex()
    digest = _hash(ident)
    intent = db.scalar(select(TaskIntent).where(TaskIntent.credential_id==credential.id,
                                               TaskIntent.request_hash==request_hash))
    if intent:
        if (intent.parameters_hash != params or intent.digest != digest or intent.action != args['action']
                or intent.task_id != args['task_id'] or intent.expected_version != args['expected_version']):
            raise AppError('IDEMPOTENCY_KEY_REUSED','请为新的操作使用新请求编号',409)
    else:
        intent = TaskIntent(digest=digest, request_hash=request_hash, parameters_hash=params,
                            credential_id=credential.id, user_id=actor.id, task_id=args['task_id'],
                            expected_version=args['expected_version'], delivery_id=args.get('delivery_id') or None,
                            action=args['action'], expires_at=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat())
    _validate(db,intent,actor)
    extra = {}
    if intent.action == 'authorize_relay':
        row = codex_relay.by_intent(db,intent) or codex_relay.request(db,intent,credential,args['workspace'])
        codex_relay.require(row.state == 'pending')
        extra['relay_id'] = row.id
    url = public_base()+'/automation?intent='+ident
    db.add(intent)
    db.commit()
    return dict(id=ident,url=url,task_id=intent.task_id,action=intent.action,expires_at=intent.expires_at,**extra)


def plugin_confirmation(db, credential, actor, ident):
    """View only: a bearer can poll its own request, never approve it."""
    intent = db.get(TaskIntent,_hash(ident))
    if not intent or intent.credential_id != credential.id or intent.user_id != actor.id:
        raise AppError('NOT_FOUND','没有找到本连接的确认请求',404)
    task = db.get(Task,intent.task_id)
    if (not task or recycled(task) or task.project_id not in actor.project_ids or
            credential.task_types and task.type not in credential.task_types):
        raise AppError('FORBIDDEN','项目或任务授权已失效',403)
    status = 'confirmed' if intent.consumed_at else 'expired' if intent.expires_at <= now() else 'pending'
    if status == 'pending':
        _validate(db,intent,actor)
    return dict(status=status, action=intent.action, number=task.number, version=intent.expected_version,
                expires_at=intent.expires_at, confirmed_at=intent.consumed_at)


def _browser_intent(db, actor, ident, *, by_relay):
    if actor.agent_id:
        raise AppError('FORBIDDEN','仅限本人网页登录确认',403)
    if not by_relay:
        return db.get(TaskIntent,_hash(ident))
    return db.scalar(select(TaskIntent).join(CodexRelay,CodexRelay.intent_digest==TaskIntent.digest)
                     .where(CodexRelay.id==ident, CodexRelay.user_id==actor.id,
                            TaskIntent.user_id==actor.id, TaskIntent.action=='authorize_relay'))


@router.get('/intents/{ident}')
def read_intent(ident: str, actor=Depends(get_principal),db=Depends(get_db)):
    return _read_intent(db,actor,ident,by_relay=False)


@router.get('/relays/{relay_id}/review')
def review_relay(relay_id: str, actor=Depends(get_principal),db=Depends(get_db)):
    return _read_intent(db,actor,relay_id,by_relay=True)


def _read_intent(db,actor,ident,*,by_relay):
    intent = _browser_intent(db,actor,ident,by_relay=by_relay)
    task, delivery = _validate(db,intent,actor)
    relay = None
    if intent.action == 'resume_here':
        row = _relay(db,intent,db.get(Task,intent.task_id))
        relay = dict(commit=row.evidence['commit'], branch=row.evidence['branch'], next=row.evidence['next'])
    info = {}
    if intent.action == 'authorize_relay':
        row = codex_relay.by_intent(db,intent)
        codex_relay.require(row and row.state == 'pending')
        device = db.get(devices.Device,row.device_id)
        info['relay'] = dict(codex_relay.public(db,row), device_name=device.name,
            needs_instructions=not task['ai_execution_confirmed'] or bool(
                (db.get(Task,row.task_id).ai_confirmations or {}).get(actor.id,{}).get('relay_id')))
    return dict(id=ident,**info,handoff=relay,action=intent.action,task_id=intent.task_id,expected_version=intent.expected_version,
                delivery_id=intent.delivery_id,expires_at=intent.expires_at,task=task,delivery=delivery)


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)
    max_handoffs: int | None = Field(default=None,ge=1,le=8)
    duration_minutes: int | None = Field(default=None,ge=5,le=120)
    ai_instructions: str | None = Field(default=None,max_length=30000)
    reason: str | None = Field(default=None,max_length=4000)
    round_evidence_confirmed: bool = Field(default=False, strict=True)


@router.post('/intents/{ident}/confirm')
def confirm(ident: str, data: Decision, actor=Depends(get_principal),db=Depends(get_db)):
    return _confirm_intent(db,actor,ident,data,by_relay=False)


@router.post('/relays/{relay_id}/review/confirm')
def confirm_relay(relay_id: str, data: Decision, actor=Depends(get_principal),db=Depends(get_db)):
    return _confirm_intent(db,actor,relay_id,data,by_relay=True)


def _confirm_intent(db,actor,ident,data,*,by_relay):
    service = TaskService(db,actor)
    service.write_lock()
    intent = _browser_intent(db,actor,ident,by_relay=by_relay)
    _validate(db,intent,actor)
    payload = dict(expected_version=intent.expected_version)
    action = intent.action
    if action != 'authorize_relay' and data.model_fields_set.intersection({'max_handoffs','duration_minutes'}):
        raise AppError('VALIDATION_ERROR','本次操作不支持自动接力')
    if action in ('authorize','revoke'):
        payload['ai_execution_confirmed'] = action=='authorize'
        if action=='authorize':
            payload['ai_instructions'] = data.ai_instructions or ''
        action = 'set_ai_execution'
    elif action in REVIEW:
        payload.update(delivery_id=intent.delivery_id,reason=(data.reason or '').strip())
        if action == 'accept':
            payload['round_evidence_confirmed'] = data.round_evidence_confirmed
        if action in ('reject','return_accepted') and not payload['reason']:
            raise AppError('VALIDATION_ERROR','请填写退回原因')
    db.info['defer_commit'] = True
    if action == 'authorize_relay':
        result = codex_relay.approve(db,intent,actor,data)
    elif action in ('start_here','resume_here'):
        if data.model_fields_set:
            raise AppError('VALIDATION_ERROR','会话领取无需其他参数')
        key = db.get(AgentCredential,intent.credential_id)
        user = db.get(User,actor.id)
        agent = Principal(user.id,user.role,user.name,key.id,list(key.scopes),list(_credential_projects(db,key,user)))
        args = dict(task_id=intent.task_id,expected_version=intent.expected_version,
                    request_id='intent-'+intent.digest,lease_seconds=900)
        validate_request_id(args['request_id'])
        validate_arguments('claim_task',args)
        if action == 'resume_here':
            # 消费交接、创建新租约和消费确认票据在同一写事务内，领取失败全部回滚。
            row = _relay(db, intent, db.get(Task,intent.task_id))
            row.state = 'received'
            db.flush()
        _execute(db,key,agent,'claim_task',args,confirmed_interactive=True)
        if action == 'resume_here':
            db.add(TaskEvent(task_id=intent.task_id, actor_id=user.id, action='receive_handoff', details={}))
        db.add(AuditEvent(actor_id=user.id,action='agent.workbench.' + action,
                          details={'agent_id':key.id,'task_id':intent.task_id}))
        result = service.get_task(intent.task_id)
    else:
        result = service.action(intent.task_id,action,payload)
    intent.consumed_at = now()
    db.commit()
    return result


@router.get('/relays')
def relays(actor=Depends(get_principal),db=Depends(get_db),include_pending: bool=False):
    service = TaskService(db,actor)
    items,history = [],[]
    if include_pending:
        if actor.agent_id:
            raise AppError('FORBIDDEN','仅限本人网页登录确认',403)
        pending = select(CodexRelay,TaskIntent).join(TaskIntent,TaskIntent.digest==CodexRelay.intent_digest).where(
            CodexRelay.user_id==actor.id, CodexRelay.state=='pending', CodexRelay.expires_at>now(),
            TaskIntent.user_id==actor.id, TaskIntent.action=='authorize_relay',
            TaskIntent.consumed_at.is_(None), TaskIntent.expires_at>now()).order_by(CodexRelay.created_at.desc())
        for relay,intent in db.execute(pending):
            try:
                task,_ = _validate(db,intent,actor)
            except AppError:
                # 项目、版本、设备及执行条件可能在发起后改变，失效请求不进入待确认列表。
                continue
            items.append(dict(codex_relay.public(db,relay),number=task['number'],title=task['title'],
                              device_name=db.get(devices.Device,relay.device_id).name,
                              created_at=relay.created_at,acceptor_id=task['acceptor_id']))
    for row,task in db.execute(select(CodexRelay,Task).join(Task,Task.id==CodexRelay.task_id).where(
            CodexRelay.user_id==actor.id, CodexRelay.state!='pending',
            CodexRelay.project_id==Task.project_id).order_by(CodexRelay.created_at.desc())):
        if len(history)>=50 and (row.state not in codex_relay.LIVE or row.expires_at<=now()):
            continue
        if not recycled(task) and service.can_access(task):
            item = dict(codex_relay.public(db,row),number=task.number,title=task.title,
                        created_at=row.created_at, acceptor_id=task.acceptor_id)
            if item['state'] in codex_relay.LIVE:
                items.append(item)
            elif len(history)<50:
                history.append(item)
    records = items+history
    if records:
        latest = dict(db.execute(select(Delivery.task_id,func.max(Delivery.version)).where(
            Delivery.task_id.in_({r['task_id'] for r in records})).group_by(Delivery.task_id)).all())
        for item in records:
            item['latest_delivery_version'] = latest.get(item['task_id'])
    return records


@router.post('/relays/{ident}/revoke')
def revoke_relay(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    row = db.get(CodexRelay, ident)
    if not row or row.user_id != actor.id or actor.agent_id:
        raise AppError('NOT_FOUND','未找到本人的接力授权',404)
    codex_relay.cancel(db,row)
    db.commit()
    return codex_relay.public(db,row)
