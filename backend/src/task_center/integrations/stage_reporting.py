"""个人和团队的自然周、自然月报告。周报直接沿用已发布的版本和授权。"""
from datetime import date as Date, datetime, timedelta
from hashlib import sha256

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from task_center.core.errors import AppError
from task_center.core.security import Principal, principal_for_user
from task_center.effort import latest_snapshot, planned_worklogs
from task_center.integrations.personal_reporting import check_personal_snapshot, personal_scope, personal_snapshot
from task_center.integrations.records import ReportSnapshot, now
from task_center.integrations.reporting import (SHANGHAI, capture_return_reasons, check_weekly_authorization,
                                                in_period, same_report_facts)
from task_center.integrations.stage_content import compose_stage
from task_center.models import Delivery, ProjectTeam, Task, TaskEvent, Team
from task_center.services import TaskService


def _next_month(day: Date) -> Date:
    return Date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def period_bounds(cadence: str, value: str | None) -> tuple[str, str, str]:
    """返回本期、下期及后一期首日，所有区间左闭右开。"""
    if cadence not in ('weekly', 'monthly'):
        raise AppError('VALIDATION_ERROR', '请选择周报或月报')
    try:
        day = datetime.now(SHANGHAI).date() if value is None else Date.fromisoformat(value)
        if value is not None and day.isoformat() != value:
            raise ValueError
        if cadence == 'monthly':
            start = day.replace(day=1)
            end = _next_month(start)
            next_end = _next_month(end)
        else:
            start = day - timedelta(days=day.weekday())
            end = start + timedelta(days=7)
            next_end = end + timedelta(days=7)
        return start.isoformat(), end.isoformat(), next_end.isoformat()
    except (TypeError, ValueError, OverflowError):
        raise AppError('VALIDATION_ERROR', '请选择有效的报告日期（YYYY-MM-DD）') from None


def _validate_scope(team_id, report_type, user_id):
    if not isinstance(team_id, str) or not team_id or report_type not in ('personal', 'team'):
        raise AppError('VALIDATION_ERROR', '请选择团队和报告类型')
    if user_id is not None and (report_type == 'team' or not isinstance(user_id, str) or not user_id):
        raise AppError('VALIDATION_ERROR', '仅个人报告可指定有效成员')


def _period_facts(db, actor, team, subject, projects, cadence, start, end, next_end):
    """按周报的成员关系、工时分摊和可见范围取材，批量读取授权文字记录。"""
    service = TaskService(db, principal_for_user(subject) if subject else actor)
    tasks, logs = {}, []
    if projects:
        filters = {'team_id': team.id, 'project_id': projects, 'status': ['todo','in_progress','pending_review','accepted']}
        with service.task_list_scope(filters, statistics=True) as rows:
            tasks = {row['id']: dict(row, events=[], deliveries=[], period_planned_minutes=0)
                     for row in rows if row['project_status'] != 'paused' and (
                         not subject or row['assignee_id'] == subject.id or subject.id in row['owner_ids']
                         or subject.id in row['collaborator_ids'])}
            logs = service.listed_worklogs(tasks)
        # 仅退回后重新执行的任务需要最新一版的验收结果。
        active = [tid for tid,t in tasks.items() if t['status'] in ('todo','in_progress')]
        for tid, summary in service._delivery_summary(active).items():
            tasks[tid]['returned_for_changes'] = summary.returned
    events = select(TaskEvent).where(TaskEvent.task_id.in_(tasks), TaskEvent.action.in_(('progress', 'reject', 'return_accepted', 'submit')))
    deliveries = select(Delivery).where(Delivery.task_id.in_(tasks))
    if subject:
        capture_return_reasons(db, list(tasks.values()))
        events = events.where(TaskEvent.actor_id == subject.id)
        deliveries = deliveries.where(Delivery.created_by == subject.id)
    for event in db.scalars(events):
        tasks[event.task_id]['events'].append(dict(action=event.action, created_at=event.created_at,
                                                   actor_id=event.actor_id, details=event.details))
    for delivery in db.scalars(deliveries):
        tasks[delivery.task_id]['deliveries'].append(dict(summary=delivery.summary, created_by=delivery.created_by,
                                                          created_at=delivery.created_at, version=delivery.version))
    worklogs = [dict(id=w.id, task_id=w.task_id, user_id=w.user_id, work_date=w.work_date, note=w.note, minutes=w.minutes)
                for w in logs
                if (not subject or w.user_id == subject.id) and in_period(w.work_date, start, end)]
    for entry in planned_worklogs(db, list(tasks), start=start, end=end):
        if (not subject or entry.user_id == subject.id) and in_period(entry.work_date, start, end):
            tasks[entry.task_id]['period_planned_minutes'] += entry.minutes
    data = dict(tasks=list(tasks.values()), worklogs=worklogs, team_id=team.id, team_name=team.name,
                subject_user_id=subject.id if subject else None, subject_user_name=subject.name if subject else None,
                report_type='personal' if subject else 'team', cutoff=now(), snapshot=False, cadence=cadence,
                start=start, end=end, next_end=next_end)
    data['stage'] = compose_stage(data)
    # 只保存报告文本和复核授权所需的标识，不复制附件、原始事件、配置或无关任务。
    used = {t['id'] for key in ('completed', 'unfinished', 'next_plan') for t in data['stage'][key]}
    data['tasks'] = [dict(id=t['id'], project_id=t['project_id']) for t in data['tasks'] if t['id'] in used]
    data['worklogs'] = [dict(id=w['id'], task_id=w['task_id'], user_id=w['user_id'])
                        for w in data['worklogs'] if w['task_id'] in used]
    data['_project_ids' if subject else '_team_project_ids'] = projects
    return data


def _team_projects(db, actor, team_id, access=None):
    from task_center.integrations.report_authorization import ReportAccess
    projects = set(db.scalars(select(ProjectTeam.project_id).filter_by(team_id=team_id)))
    if not projects:
        return [], True
    service = (access or ReportAccess(db, actor, [])).service
    allowed = sorted(pid for pid in projects if service.reads_work(Task(project_id=pid, owner_team_id=team_id)))
    return allowed, len(projects) == len(allowed)


def _check_month(db, actor, row, projects, access=None):
    if row.subject_user_id:
        if access:
            access.check_personal(row, projects)
        else:
            check_personal_snapshot(db, actor, row)
    else:
        captured = row.data.get('_team_project_ids')
        if captured is None or not set(captured).issubset(projects):
            raise AppError('SNAPSHOT_SCOPE_CHANGED', '团队月报的项目管理权限已变化', 403)
        if access:
            access.check_team_fields(row.data)
        else:
            check_weekly_authorization(db, actor, row.data)


def _month(db, actor, team_id, user_id, start, end, next_end, snapshot_id, generate, refresh_reason):
    from task_center.extended import report_team, require_complete_team_scope

    if user_id:
        subject, projects = personal_scope(db, actor, team_id, user_id)
        team = db.get(Team, team_id)
        can_generate = True
        scope = sha256(','.join(projects).encode()).hexdigest()[:16]
        key = f'monthly:personal:{team_id}:{user_id}:{start}:{scope}'
    else:
        subject = None
        team = report_team(db, actor, team_id)
        projects, can_generate = _team_projects(db, actor, team_id)
        if generate:
            projects = require_complete_team_scope(db, actor, team_id)
        key = f'monthly:team:{team_id}:{start}'
    previous = None if snapshot_id or not can_generate else latest_snapshot(db, key)
    row = db.get(ReportSnapshot, snapshot_id) if snapshot_id else previous
    if snapshot_id and (not row or row.cadence != 'monthly' or row.team_id != team_id
                        or row.subject_user_id != user_id or row.week_start != start):
        raise AppError('NOT_FOUND', '月报版本不存在', 404)
    if not row or refresh_reason:
        data = _period_facts(db, actor, team, subject, projects, 'monthly', start, end, next_end)
        if not generate:
            return dict(data, can_generate=can_generate)
        if not previous or not same_report_facts(previous.data, data):
            revision = previous.revision + 1 if previous else 1
            if previous:
                key = f'{key}:revision:{revision}'
                data['recalculation_reason'] = refresh_reason
            row = ReportSnapshot(cadence='monthly', snapshot_key=key, team_id=team_id, subject_user_id=user_id,
                                 revision=revision, supersedes_id=previous.id if previous else None,
                                 week_start=start, cutoff=data['cutoff'], data=data, created_by=actor.id)
            try:
                with db.begin_nested():
                    db.add(row)
            except IntegrityError:
                row = db.scalar(select(ReportSnapshot).filter_by(snapshot_key=key))
                if not row:
                    raise
    _check_month(db, actor, row, projects)
    if generate:
        db.commit()
    return dict(row.data, snapshot=True, snapshot_id=row.id, revision=row.revision, supersedes_id=row.supersedes_id,
                cutoff=row.cutoff,
                can_generate=can_generate)


def stage_report(db: Session, actor: Principal, team_id: str, report_type: str, cadence: str,
                 user_id: str | None = None, date: str | None = None, snapshot_id: str | None = None,
                 generate: bool = False, refresh: bool = False, *,
                 refresh_reason: str = '订阅到期，按最新工作记录生成') -> dict:
    from task_center.extended import report_team, weekly_snapshot

    _validate_scope(team_id, report_type, user_id)
    if actor.role == 'viewer' and generate:
        raise AppError('FORBIDDEN', '只读成员不能保存报告', 403)
    if refresh and (not generate or snapshot_id):
        raise AppError('VALIDATION_ERROR', '按最新工作记录保存时不能指定历史版本')
    reason = refresh_reason if refresh else ''
    start, end, next_end = period_bounds(cadence, date)
    if report_type == 'personal':
        user_id = user_id or actor.id
    if cadence == 'monthly':
        data = _month(db, actor, team_id, user_id, start, end, next_end, snapshot_id, generate, reason)
    else:
        if user_id:
            data = personal_snapshot(db, actor, team_id, user_id, start, generate, snapshot_id=snapshot_id, refresh_reason=reason, with_details=False)
            data['can_generate'] = True
        else:
            projects, complete = _team_projects(db, actor, team_id)
            if not complete and not generate and not snapshot_id:
                # 管理部分项目时不得读取全队快照，仍可预览本人的管理范围。
                team = report_team(db, actor, team_id)
                preview = _period_facts(db, actor, team, None, projects, cadence, start, end, next_end)
                return dict(preview, can_generate=False, can_export=False)
            # 固定快照和发信分开。只有原有显式发送入口与订阅调度负责创建投递。
            data = weekly_snapshot(db, actor, team_id, start, [], generate, snapshot_id=snapshot_id, refresh_reason=reason, with_details=False)
            data['can_generate'] = complete
        data.update(cadence=cadence, start=start, end=end, next_end=next_end)
        data['stage'] = compose_stage(data)
    if actor.role == 'viewer':
        data['can_generate'] = False
    data['can_export'] = bool(data['snapshot'])
    return data


def stage_history(db: Session, actor: Principal, team_id: str, report_type: str,
                  cadence: str, user_id: str | None = None) -> list[dict]:
    from task_center.extended import report_team, weekly_history
    from task_center.integrations.report_authorization import ReportAccess, history_rows
    from task_center.report_subscriptions import personal_history

    _validate_scope(team_id, report_type, user_id)
    period_bounds(cadence, None)
    if cadence == 'weekly':
        rows = (personal_history(team_id, user_id, db, actor) if report_type == 'personal'
                else weekly_history(team_id, db, actor))
        return [dict(item, start=item['week_start'], cadence=cadence) for item in rows]
    if report_type == 'personal':
        user_id = user_id or actor.id
        subject, projects = personal_scope(db, actor, team_id, user_id)
        reader = principal_for_user(subject)
    else:
        report_team(db, actor, team_id)
        reader = actor
    snapshots = history_rows(db, team_id, user_id, cadence)
    if not snapshots:
        return []
    access = ReportAccess(db, reader, (row.data for row in snapshots))
    if report_type == 'team':
        projects, _ = _team_projects(db, actor, team_id, access)
    projects = set(projects)
    result = []
    for row in snapshots:
        try:
            _check_month(db, actor, row, projects, access)
        except AppError:
            continue
        result.append(dict(snapshot_id=row.id, start=row.week_start, cutoff=row.cutoff, revision=row.revision,
                           supersedes_id=row.supersedes_id,
                           subject_user_id=user_id, subject_user_name=row.data.get('subject_user_name'),
                           report_type=report_type, cadence=cadence))
    return result


def render_stage_email(report: dict) -> str:
    from task_center.integrations.stage_content import stage_text
    from task_center.integrations.weekly_mail import render_weekly_email

    if report.get('cadence') == 'monthly':
        return stage_text(report)
    return render_weekly_email(report)
