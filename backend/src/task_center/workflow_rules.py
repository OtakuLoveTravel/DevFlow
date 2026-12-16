"""规则仅允许生成普通草稿或提醒。外部摘要不包含项目、成员、任务正文。"""
from datetime import UTC, datetime, timedelta
import logging
import os
import re
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from task_center.core import database
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.inbox import preferences
from task_center.models import Project, ProjectTeam, User, Task, TaskEvent
from task_center.records03 import Rule, RuleRun, FlowRef
from task_center.services import TaskService


class RuleInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    project_id: str = Field(min_length=1, max_length=80)
    team_id: str = ''
    action: Literal['draft', 'remind']
    trigger: Literal['daily', 'weekly', 'due', 'status'] = 'daily'
    status: Literal['todo', 'in_progress', 'pending_review'] = 'todo'
    lead_days: int = Field(0, ge=0, le=30)
    priority: Literal['','low','normal','high','urgent'] = ''
    mine: bool = False
    weekday: int = Field(0, ge=0, le=6)
    hour: int = Field(9, ge=0, le=23)
    timezone: str = 'Asia/Shanghai'
    channel: Literal['inbox', 'feishu', 'dingtalk', 'wecom'] = 'inbox'

    @model_validator(mode='after')
    def valid(self):
        try:
            ZoneInfo(self.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError('时区无效') from None
        if self.trigger != 'due' and self.lead_days:
            raise ValueError('提前提醒只适用于到期规则')
        if self.action == 'draft' and (self.mine or self.priority):
            raise ValueError('草稿不支持提醒条件')
        if self.action == 'draft' and (not self.team_id or self.trigger not in ('daily', 'weekly')
                                       or self.channel != 'inbox'):
            raise ValueError('仅支持周期生成普通草稿')
        return self


ENDPOINTS = {
    'feishu': 'https://open.feishu.cn/open-apis/bot/v2/hook/',
    'wecom': 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=',
    'dingtalk': 'https://oapi.dingtalk.com/robot/send?access_token=',
}


def channels():
    return [name for name in ENDPOINTS if re.fullmatch(r'[a-zA-Z0-9_-]+', os.getenv('DEVFLOW_BOT_' + name.upper(), ''))]


def send_summary(channel, count):
    text = f'DevFlow · {count} 项提醒，请登录收件箱核对 / Review {count} reminders in your inbox.'
    payload = ({'msg_type': 'text', 'content': {'text': text}} if channel == 'feishu'
               else {'msgtype': 'text', 'text': {'content': text}})
    # 令牌仅来自服务端配置。底层 transport 避免 HTTP 客户端的请求日志包含机器人密钥。
    with httpx.HTTPTransport(trust_env=False, retries=0) as transport:
        request = httpx.Request('POST', ENDPOINTS[channel] + os.environ['DEVFLOW_BOT_' + channel.upper()],
                                json=payload, extensions={'timeout': httpx.Timeout(5).as_dict()})
        response = transport.handle_request(request)
        response.request = request
        response.read()
    response.raise_for_status()
    return response.json().get('code' if channel == 'feishu' else 'errcode') == 0


def validate(db, actor, spec):
    service = TaskService(db, actor)
    if actor.agent_id or actor.role == 'viewer' or not service.project_access(spec.project_id):
        raise AppError('FORBIDDEN', '无权配置该项目', 403)
    if spec.action == 'draft' and (not service.can_create_tasks(spec.project_id) or not db.scalar(
        select(ProjectTeam.id).where(ProjectTeam.project_id == spec.project_id, ProjectTeam.team_id == spec.team_id)
    )):
        raise AppError('FORBIDDEN', '请检查项目及团队授权', 403)
    if spec.channel != 'inbox' and (actor.role != 'admin' or spec.channel not in channels()):
        raise AppError('FORBIDDEN', '企业渠道未启用', 403)
    return service


def preview(db, actor, spec, clock):
    service = validate(db, actor, spec)
    local = clock.astimezone(ZoneInfo(spec.timezone))
    paused = db.get(Project, spec.project_id).status != 'active'
    matches = []
    if spec.action == 'remind' and not paused:
        for task in service.list_tasks({'project_id': spec.project_id}):
            if task['status'] not in ('todo', 'in_progress', 'pending_review'):
                continue
            if spec.mine and actor.id not in (task['assignee_id'], *task['collaborator_ids']):
                continue
            if spec.priority and task['priority'] != spec.priority:
                continue
            if spec.trigger == 'due' and (not task['due_date'] or task['due_date'] > (local.date()+timedelta(days=spec.lead_days)).isoformat()):
                continue
            if spec.trigger == 'status' and task['status'] != spec.status:
                continue
            matches.append({key: task[key] for key in ('id', 'number', 'title', 'version')})
    target = local.replace(hour=spec.hour, minute=0, second=0, microsecond=0)
    if spec.trigger == 'weekly':
        target += timedelta(days=(spec.weekday - local.weekday()) % 7)
    return dict(paused=paused, matches=matches, due=target <= local and not paused,
                scheduled=target.isoformat(), draft=spec.action == 'draft' and not paused)


def save_rule(db, actor, spec, ident=None, version=None):
    validate(db, actor, spec)
    if ident:
        rule = owned(db, actor, ident, version)
        if rule.spec['project_id'] != spec.project_id:
            raise AppError('VALIDATION_ERROR', '请为其他项目新建规则')
        for pending in db.scalars(select(RuleRun).filter_by(rule_id=ident, status='deferred')):
            pending.status = 'reminded'
        rule.version += 1
        rule.spec = spec.model_dump()
    else:
        rule = Rule(owner=actor.id, spec=spec.model_dump())
        db.add(rule)
    db.commit()
    return rule


def owned(db, actor, ident, version):
    rule = db.get(Rule, ident)
    if not rule or rule.owner != actor.id:
        raise AppError('NOT_FOUND', '未找到该规则', 404)
    if rule.version != version:
        raise AppError('VERSION_CONFLICT', '请刷新规则', 409)
    return rule


def run_rule(db, ident, clock):
    # SQLite 写锁覆盖检查、去重、业务变更和投递占位。网络 I/O 在提交之后进行。
    connection = db.connection()
    if not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
    rule = db.get(Rule, ident, populate_existing=True)
    if not rule or not rule.enabled:
        db.rollback()
        return
    spec = RuleInput.model_validate(rule.spec)
    local = clock.astimezone(ZoneInfo(spec.timezone))
    slot = local.date().isoformat()
    waiting = db.scalar(select(RuleRun).where(RuleRun.rule_id == ident, RuleRun.status == 'deferred'))
    if not waiting:
        if local.hour < spec.hour or (spec.trigger == 'weekly' and local.weekday() != spec.weekday):
            db.rollback()
            return
        if spec.trigger == 'status':
            # 只在进入指定状态时重新评估，更新进度、规则写入和其他提醒不参与触发。
            prior = db.scalar(select(RuleRun).where(RuleRun.rule_id == ident,
                RuleRun.slot.like(f'status:{rule.version}:%')).order_by(RuleRun.created_at.desc()).limit(1))
            floor = int(prior.slot.rsplit(':', 1)[1]) if prior else 0
            changes = db.execute(select(FlowRef.seq, TaskEvent.task_id).select_from(FlowRef)
                                 .join(TaskEvent, TaskEvent.id == FlowRef.event_id)
                                 .join(Task, Task.id == TaskEvent.task_id)
                                 .where(FlowRef.seq > floor, Task.project_id == spec.project_id,
                                        Task.status == spec.status, TaskEvent.action.in_(
                                            ['publish','start','submit','reject','resume','return_accepted']))
                                 .order_by(FlowRef.seq)).all()
            if prior and not changes:
                db.rollback()
                return
            slot = f'status:{rule.version}:{changes[-1][0] if changes else 0}'
        if db.scalar(select(RuleRun.id).where(RuleRun.rule_id == ident, RuleRun.slot == slot)):
            db.rollback()
            return
    run = waiting or RuleRun(rule_id=ident, slot=slot, tasks={}, status='skipped')
    user = db.get(User, rule.owner, populate_existing=True)
    try:
        if not user or not user.active or user.must_change_password:
            raise AppError('FORBIDDEN', '账号不可用', 403)
        actor = principal_for_user(user)
        plan = preview(db, actor, spec, clock)
        if waiting:
            plan['matches'] = [t for t in plan['matches'] if waiting.tasks.get(t['id']) == t['version']]
            run.status = 'skipped'
        if spec.trigger == 'status' and not waiting and prior:
            changed_ids = {task_id for _, task_id in changes}
            plan['matches'] = [t for t in plan['matches'] if t['id'] in changed_ids]
        if plan['paused']:
            run.status = 'paused'
        elif spec.action == 'draft':
            db.info['defer_commit'] = True
            try:
                task = TaskService(db, actor).create_task(dict(project_id=spec.project_id, title=spec.title,
                                                              owner_team_id=spec.team_id, type='development'))
            finally:
                db.info.pop('defer_commit', None)
            run.tasks = {task['id']: task['version']}
            run.status = 'created'
        elif plan['matches']:
            run.tasks = {t['id']: t['version'] for t in plan['matches']}
            run.status = 'reminded'
            prefs = preferences(db, actor)
            if spec.channel != 'inbox' and prefs['push'] and spec.channel not in prefs.get('muted', []):
                hour = clock.astimezone(ZoneInfo('Asia/Shanghai')).hour
                start, end = prefs['quiet_start'], prefs['quiet_end']
                if (hour - start) % 24 < (end - start) % 24:
                    run.status = 'deferred'
                    db.add(run)
                    db.commit()
                    return run
                unresolved = db.scalar(select(RuleRun.id).where(
                    RuleRun.rule_id == ident, RuleRun.status.in_(['sending', 'unknown'])))
                if not unresolved:
                    run.status = 'sending'
    except AppError as exc:
        db.rollback()
        run.status = exc.code
        rule.enabled = False
        rule.version += 1
    db.add(run)
    db.commit()
    if run.status == 'sending':
        try:
            run.status = 'sent' if send_summary(spec.channel, len(run.tasks)) else 'failed'
        except (httpx.HTTPError, ValueError, AttributeError, KeyError):
            run.status = 'unknown'
        db.commit()
    return run


def scheduler_tick():
    with database.SessionLocal() as db:
        ids = list(db.scalars(select(Rule.id).where(Rule.enabled.is_(True))))
    for ident in ids:
        try:
            with database.SessionLocal() as db:
                run_rule(db, ident, datetime.now(UTC))
        except Exception:
            logging.getLogger(__name__).error('Rule tick failed for %s', ident)
