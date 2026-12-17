"""项目活动、证据报告和风险简报的 Web 与 MCP 入口。"""
import csv
import hashlib
import io
import hmac
import json
import os
import re
import secrets
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal, principal_for_user
from task_center.integrations.activity import parse_task_numbers
from task_center.integrations.activity_store import Activity, Brief, RiskSetting, Source
from task_center.integrations.evidence import manager, report, require, scope, visible
from task_center.models import Project, Task, User, now
from task_center.services import TaskService

router = APIRouter(prefix='/api/v1/feature-04')
AUTH = Depends(get_principal)
DB = Depends(get_db)
KINDS = ('git','merge','review','ci','build','deploy','document','ai','test','case','block','unblock','intervention')


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ActivityInput(Input):
    source: str = Field(default='manual', min_length=1, max_length=150)
    event_id: str = Field(default='', min_length=1, max_length=200)
    task_id: str | None = None
    kind: Literal['git','merge','review','ci','build','deploy','document','ai','test','case','block','unblock','intervention']
    outcome: Literal['failed','succeeded'] | None = None
    occurred_at: datetime
    evidence_ref: str = Field(min_length=1, max_length=500)
    message: str = Field(default='', max_length=20000)


class Binding(Input):
    name: str = Field(pattern=r'^[a-zA-Z0-9_.-]+(?:/[a-zA-Z0-9_.-]+)+$', max_length=150)
    enabled: bool = True


class Correction(Input):
    task_id: str | None
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=200)


def connector(db, project, name):
    return db.scalar(select(Source).filter_by(project_id=project, name=name))


@router.get('/projects')
def projects(actor=AUTH, db=DB):
    return [dict(id=p['id'], name=p['name']) for p in TaskService(db, actor).get_visible_projects()]


@router.post('/{project}/source')
def bind(data: Binding, project: str, actor=AUTH, db=DB):
    scope(db, actor, project, write=True)
    require(manager(db, actor, project))
    row = connector(db, project, data.name)
    if not row:
        row = Source(project_id=project, name=data.name)
        db.add(row)
    token = secrets.token_urlsafe(32)
    row.owner = actor.id
    row.enabled = data.enabled
    row.token_hash = hashlib.sha256(token.encode()).hexdigest()
    db.commit()
    return dict(id=row.id, token=token if row.enabled else None)


def save(db, actor, project, data, tasks, *, hook=False):
    require(not re.search(r'[\x00-\x1f]',data.event_id), '无效事件编号', 400)
    require(data.occurred_at.utcoffset() is not None, '活动时间须含时区', 400)
    stamp = data.occurred_at.astimezone(UTC).isoformat()
    require(not re.search(r'[\x00-\x1f]|^/|^[A-Za-z]:|://[^/]*@|[?#]', data.evidence_ref), '请提供无凭证的证据编号或链接', 400)
    source = data.source
    if source == 'manual':
        source = 'manual:' + actor.id
    else:
        binding = connector(db, project, source)
        require(binding and binding.enabled, '来源未绑定或已停用')
    event_id = data.event_id
    if data.kind == 'git':
        require(re.fullmatch(r'[a-fA-F0-9]{40}|[a-fA-F0-9]{64}', event_id), '请提供完整提交哈希', 400)
        event_id = event_id.lower()
    numbers = parse_task_numbers(data.message)
    task_id = data.task_id
    if task_id is None and len(numbers) == 1:
        matches = [t.id for t in tasks.values() if t.number.upper() == numbers[0]]
        task_id = matches[0] if len(matches)==1 else None
    require(task_id is None or task_id in tasks, '任务不可用', 404)
    if not event_id:
        require(not hook and data.source == 'manual' and data.kind != 'git', '无效事件编号', 400)
        # 只对手填记录生成内部去重键。保留用户输入的证据，说明仅用于匹配。
        content = json.dumps([task_id, data.kind, stamp, data.evidence_ref, data.outcome], separators=(',', ':'))
        event_id = 'manual:' + hashlib.sha256(content.encode()).hexdigest()
    row = db.scalar(select(Activity).filter_by(project_id=project, source=source, event_id=event_id))
    if row:
        same_event = row.kind == data.kind and (row.kind == 'git' or (
            row.occurred_at == stamp and row.evidence_ref == data.evidence_ref and row.outcome == data.outcome))
        same_target = row.task_id == task_id and (task_id or row.actor_id == actor.id)
        require(same_event and (hook or same_target), '事件已存在或内容冲突', 409)
        return row
    row = Activity(project_id=project, actor_id=actor.id, source=source, event_id=event_id,
                   task_id=task_id, kind=data.kind, occurred_at=stamp, evidence_ref=data.evidence_ref, outcome=data.outcome, automated=hook)
    db.add(row)
    db.flush()
    return row


@router.post('/{project}/activity')
def record(data: ActivityInput, project: str, actor=AUTH, db=DB):
    tasks = visible(db, actor, project, write=True)
    row = save(db, actor, project, data, tasks)
    db.commit()
    return dict(id=row.id, task_id=row.task_id)


@router.get('/{project}/activity')
def timeline(project: str, actor=AUTH, db=DB):
    tasks = visible(db, actor, project)
    manage = manager(db, actor, project)
    writable = actor.role != 'viewer' and db.get(Project, project).status != 'paused'
    service = TaskService(db, actor)
    choices = [dict(id=t.id, number=t.number, title=t.title) for t in tasks.values()
               if writable and service.can_access(t, True)]
    items = []
    for row in db.scalars(select(Activity).filter_by(project_id=project).order_by(Activity.occurred_at.desc(), Activity.id)):
        if row.task_id and row.task_id not in tasks or not row.task_id and not (manage or row.actor_id == actor.id):
            continue
        editable = writable and (manage or row.actor_id == actor.id and (
            not row.task_id or service.can_access(tasks[row.task_id], True)))
        items.append(dict(id=row.id, number=tasks[row.task_id].number if row.task_id else None,
                          source=row.source.split(':')[0], event_id=row.event_id, task_id=row.task_id,
                          occurred_at=row.occurred_at, kind=row.kind, evidence_ref=row.evidence_ref,
                          version=row.version, automated=row.automated, outcome=row.outcome, editable=editable, history=[
                              h for h in row.history if manage and all(not h[k] or h[k] in tasks for k in ('before','after'))]))
    sources = [dict(id=r.id, name=r.name, enabled=r.enabled) for r in db.scalars(select(Source).filter_by(project_id=project))
               if manage or r.enabled and choices]
    return dict(items=items, sources=sources, tasks=choices, manage=manage, writable=writable)


@router.post('/{project}/activity/{key}')
def correct(data: Correction, project: str, key: str, actor=AUTH, db=DB):
    tasks = visible(db, actor, project, write=True)
    row = db.get(Activity, key)
    require(row and row.project_id == project and (manager(db, actor, project) or row.actor_id == actor.id)
            and (not row.task_id or row.task_id in tasks) and (not data.task_id or data.task_id in tasks), '记录不可用', 404)
    require(row.version == data.version, '记录已变化，请刷新', 409)
    require(data.task_id != row.task_id and data.task_id != '', '请选择不同的归属', 400)
    row.history = [*row.history, dict(before=row.task_id, after=data.task_id, reason=data.reason, at=now(), actor=actor.id)]
    row.version += 1
    row.task_id = data.task_id
    db.commit()
    return dict(version=row.version)


def incoming(payload, name):
    repo = payload.get('project') or payload.get('repository') or {}
    require((repo.get('full_name') or repo.get('path_with_namespace')) == name, '仓库不匹配')
    if 'activities' in payload:
        for item in payload['activities']:
            yield ActivityInput(source=name, task_id=None, **item)
        return
    attrs = payload.get('object_attributes') or {}
    pr = payload.get('pull_request') or payload.get('merge_request') or {}
    review = payload.get('review') or payload.get('comment') or {}
    run = payload.get('workflow_run') or {}
    if payload.get('object_kind') == 'note':
        review = attrs
    if payload.get('deployment'):
        target = payload.get('deployment_status') or payload['deployment']
        kind = 'deploy'
        message = ' '.join(str(x or '') for x in (payload['deployment'].get('description'),
                           payload['deployment'].get('ref'), target.get('description')))
    elif payload.get('object_kind') == 'build':
        kind = 'build'
        target = dict(id=payload['build_id'], status=payload['build_status'],
                      updated_at=payload.get('build_finished_at') or payload.get('build_started_at')
                      or payload.get('build_created_at'))
        message = (payload.get('commit') or {}).get('message','')
    elif payload.get('check_run'):
        target = payload['check_run']
        if target['status'] != 'completed':
            return
        kind = 'ci'
        message = ' '.join(str(x or '') for x in (target.get('name'), (target.get('check_suite') or {}).get('head_branch')))
    elif run:
        if run['status'] != 'completed':
            return
        target = run
        kind = 'ci'
        message = (run.get('head_commit') or {}).get('message','')
    elif pr:
        target = review or pr
        kind = 'review' if review else 'merge'
        message = pr['title']
    elif payload.get('object_kind') in ('pipeline','merge_request','note','deployment'):
        kind = {'pipeline':'ci','merge_request':'merge','note':'review','deployment':'deploy'}[payload['object_kind']]
        target = attrs or payload
        message = attrs.get('title') or attrs.get('note') or (payload.get('commit') or {}).get('message','')
    else:
        require(len(payload['commits']) >= payload.get('total_commits_count',0), '推送已截断，请分批补录', 400)
        for item in payload['commits']:
            yield ActivityInput(source=name, event_id=item['id'], kind='git', message=item['message'],
                                occurred_at=item['timestamp'], evidence_ref=item.get('url') or item['id'])
        return
    stamp = target.get('completed_at') or target.get('submitted_at') or target.get('updated_at') or target.get('created_at')
    number = target.get('id') or target['deployment_id']
    ref = target.get('html_url') or target.get('url') or f'{kind}-{number}'
    outcome = {'failure':'failed','failed':'failed','success':'succeeded'}.get(target.get('conclusion') or target.get('status') or target.get('state'))
    namespace = 'check_run' if payload.get('check_run') else 'review_comment' if pr and payload.get('comment') else kind
    yield ActivityInput(source=name, event_id=f'{namespace}:{number}:{stamp}', kind=kind, outcome=outcome,
                        message=message, occurred_at=stamp.replace(' UTC','+00:00'), evidence_ref=ref)


@router.post('/hooks/{source_id}')
async def receive(source_id: str, request: Request, db=DB):
    body = bytearray()
    async for block in request.stream():
        body.extend(block)
        require(len(body) <= 2_000_000, '请求过大', 413)
    db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    row = db.get(Source, source_id)
    require(row and row.enabled)
    token = request.headers.get('x-gitlab-token') or request.headers.get('x-gitee-token') or request.headers.get('x-activity-token','')
    secret = os.getenv('DEVFLOW_GITHUB_' + source_id, '')
    valid = hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), row.token_hash)
    if secret:
        signature = 'sha256=' + hmac.new(secret.encode(), body, 'sha256').hexdigest()
        valid = valid or hmac.compare_digest(signature.encode(), request.headers.get('x-hub-signature-256','').encode())
    require(valid)
    owner = db.get(User, row.owner)
    require(owner and owner.active and not owner.must_change_password)
    actor = principal_for_user(owner)
    tasks = visible(db, actor, row.project_id, write=True)
    require(manager(db, actor, row.project_id))
    try:
        for data in incoming(json.loads(body), row.name):
            save(db, actor, row.project_id, data, tasks, hook=True)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise AppError('VALIDATION_ERROR', '活动格式无效') from None
    db.commit()
    return {'ok': True}


class Rule(Input):
    rule: str
    disabled: bool
    task_id: str | None = None
    version: int | None = None


@router.get('/{project}/risks')
def get_risks(project: str, as_of: date, actor=AUTH, db=DB):
    from task_center.integrations.project_risks import risks
    return risks(db, actor, project, as_of)


@router.post('/{project}/rules')
def configure(data: Rule, project: str, actor=AUTH, db=DB):
    from task_center.integrations.project_risks import RULES
    service = scope(db, actor, project, write=True)
    require(manager(db, actor, project) and data.rule in RULES)
    key = data.rule
    if data.task_id:
        task = service._load(data.task_id)
        require(task.project_id == project)
        require(data.version == task.version, '请刷新任务', 409)
        key += f':{task.id}:{task.version}'
    row = db.scalar(select(RiskSetting).filter_by(project_id=project, key=key))
    if not row:
        row = RiskSetting(project_id=project, key=key)
        db.add(row)
    row.actor_id, row.disabled, row.updated_at = actor.id, data.disabled, now()
    db.commit()
    return {'ok':True}


@router.get('/{project}/report')
def preview(project: str, cadence: str, day: date, team: bool=False, actor=AUTH, db=DB):
    return report(db, actor, project, cadence, day, team)


@router.post('/{project}/briefs')
def snapshot(project: str, cadence: str, day: date, team: bool=False, actor=AUTH, db=DB):
    scope(db, actor, project, write=True)
    content = report(db, actor, project, cadence, day, team)
    last = db.scalar(select(Brief).filter_by(actor_id=actor.id, project_id=project).order_by(Brief.created_at.desc()))
    if not last or last.content != content:
        last = Brief(actor_id=actor.id, project_id=project, content=content)
        db.add(last)
        db.commit()
    return dict(id=last.id)


def briefs(db, actor, project, key=None):
    tasks = visible(db, actor, project)
    stmt = select(Brief).filter_by(actor_id=actor.id, project_id=project)
    if key:
        stmt = stmt.filter_by(id=key)
    activities = {r.id:r for r in db.scalars(select(Activity).filter_by(project_id=project))}
    for row in db.scalars(stmt.order_by(Brief.created_at.desc())):
        if row.content['team'] and not manager(db, actor, project):
            continue
        if all(i['task_id'] in tasks and all('source' not in e or (
                e['id'] in activities and activities[e['id']].task_id == i['task_id']
                and activities[e['id']].version == e['version']) for e in i['evidence']) for i in row.content['items']):
            yield row


@router.get('/{project}/briefs')
def history(project: str, actor=AUTH, db=DB):
    return [dict(id=b.id, created_at=b.created_at, start=b.content['start'], cadence=b.content['cadence'],
                 team=b.content['team']) for b in briefs(db, actor, project)]


@router.get('/{project}/briefs/{key}')
def recall(project: str, key: str, actor=AUTH, db=DB):
    row = next(briefs(db, actor, project, key), None)
    require(row, '快照不可用', 404)
    return row.content


@router.get('/{project}/download')
def download(project: str, cadence: str, day: date, fmt: Literal['docx','xlsx','pptx','txt'],
             team: bool=False, key: str | None=None, english: bool=False, actor=AUTH, db=DB):
    from task_center.integrations.brief_export import export
    content = recall(project, key, actor, db) if key else report(db, actor, project, cadence, day, team)
    return Response(export(content, fmt, english), media_type='application/octet-stream',
                    headers={'Cache-Control':'no-store','Content-Disposition':f'attachment; filename="brief-{content["start"]}.{fmt}"'})


def schema(fields, required):
    return dict(type='object', properties=fields, required=required, additionalProperties=False)


STR = dict(type='string', minLength=1, maxLength=500)
COMMON = dict(project_id=STR)
WRITE = dict(source=STR, event_id=STR, task_id=STR, occurred_at=STR, evidence_ref=STR,
             request_id=STR, lease_id=STR, expected_version=dict(type='integer', minimum=1))
MCP_SCHEMAS = {
    'record_activity':schema({**WRITE, 'kind':dict(type='string',enum=list(KINDS)), 'outcome':dict(enum=['failed','succeeded'])}, [*WRITE,'kind']),
    'link_git_commit':schema(WRITE, list(WRITE)),
    'get_project_risks':schema(dict(**COMMON, as_of=STR, expand=dict(type='boolean')), ['project_id','as_of']),
}
for cadence, param in (('daily','day'),('weekly','week_start'),('monthly','month_start')):
    MCP_SCHEMAS[f'get_{cadence}_report'] = schema({**COMMON, param:STR, 'team':dict(type='boolean'), 'format':dict(enum=['json','csv'])}, [param])
MCP_DESCRIPTIONS = {
    'record_activity':'持有效租约记录活动证据。不会送验或验收。source 使用项目绑定名称或 manual。',
    'link_git_commit':'持有效租约关联提交，event_id 使用完整 SHA，source 使用项目绑定仓库名。',
    'get_project_risks':'查看授权项目前三项风险，expand=true 展开来源与指标。',
    'get_daily_report':'北京日期只读日报，省略项目查询全部授权项目。format=csv 显式导出受权任务明细。',
    'get_weekly_report':'北京周一开始的只读周报，返回来源和缺口。format=csv 显式导出受权任务明细。',
    'get_monthly_report':'北京月初开始的只读月报，返回晨会提纲。format=csv 显式导出受权任务明细。',
}
MCP_WRITES = {'record_activity','link_git_commit'}
MCP_SCOPES = {k:'tasks:write' if k in MCP_WRITES else 'tasks:manage' if k=='get_project_risks' else 'tasks:read'
              for k in MCP_SCHEMAS}


def check_access(db, credential, actor, name, a):
    from task_center.entrypoints.mcp import service
    require(credential.active and not service.credential_expired(credential) and credential.id == actor.agent_id
            and credential.user_id == actor.id and name in MCP_SCOPES)
    service.ensure_scope(credential, 'tasks:read')
    service.ensure_scope(credential, MCP_SCOPES[name])
    if name in MCP_WRITES:
        service.validate_request_id(a['request_id'])
        task, _ = service.valid_lease(db, credential, actor, a['task_id'], a['lease_id'])
        require(task.version == a['expected_version'], '请刷新任务版本', 409)
        if a['source'] != 'manual':
            binding = connector(db, task.project_id, a['source'])
            require(binding and binding.enabled)
    if a.get('project_id'):
        scope(db, actor, a['project_id'], credential)


def _report_csv(reports, cadence, day):
    """Export the authorized task projection, never source messages or attachment links."""
    out = io.StringIO(newline='')
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    columns = ('number','title','status','progress','due_date','accepted_at','risk')
    writer.writerow(('project_id','period_start','period_end_exclusive','scope',*columns,'evidence_kinds'))

    def cell(value):
        if value is None:
            return ''
        text = str(value)
        # Strip NUL and neutralize spreadsheet formula/control prefixes, even after whitespace.
        text = text.replace(chr(0), '')
        if text.startswith(('\t','\r','\n')) or text.lstrip('\ufeff \t\r\n').startswith(('=','+','-','@','＝','＋','－','＠')):
            return "'" + text
        return text

    for project in reports:
        for item in project['items']:
            writer.writerow(cell(value) for value in (
                project['project_id'],project['start'],project['end_exclusive'],'team' if project['team'] else 'personal',
                *(item.get(key) for key in columns),
                ','.join(sorted({fact['kind'] for fact in item['evidence']}))))
            if out.tell() > 512_000:
                raise AppError('VALIDATION_ERROR','报告太大，请选择单个项目或较短周期')
    return dict(filename=f'devflow-report-{cadence}-{day.isoformat()}.csv',
                mime_type='text/csv;charset=utf-8', content=out.getvalue())


def execute(db, credential, actor, name, a):
    from task_center.integrations.project_risks import risks
    check_access(db, credential, actor, name, a)
    if name in MCP_WRITES:
        task = db.get(Task, a['task_id'])
        try:
            data = ActivityInput(**{k:a[k] for k in ('source','event_id','occurred_at','evidence_ref','task_id')},
                                 kind=a.get('kind','git'), outcome=a.get('outcome'))
        except ValidationError:
            raise AppError('VALIDATION_ERROR','活动参数无效') from None
        row = save(db, actor, task.project_id, data, {task.id:task})
        return dict(id=row.id)
    param, cadence = {'get_daily_report':('day','day'),'get_weekly_report':('week_start','week'),
                      'get_monthly_report':('month_start','month')}.get(name, ('as_of',None))
    try:
        day = date.fromisoformat(a[param])
    except ValueError:
        raise AppError('VALIDATION_ERROR','日期无效') from None
    if not cadence:
        result = risks(db, actor, a['project_id'], day, credential)
        if not a.get('expand'):
            active = [r for r in result['items'] if not r['dismissed']]
            return dict(total=len(active), expand=dict(tool=name, arguments={**a, 'expand':True}), as_of=str(day), complete=result['complete'], updated_at=result['updated_at'],
                        items=active[:3])
        return result
    require((cadence!='week' or not day.weekday()) and (cadence!='month' or day.day==1), '请使用周期首日', 400)
    if a.get('project_id'):
        result = report(db, actor, a['project_id'], cadence, day, a.get('team',False), credential)
        return _report_csv([result], cadence, day) if a.get('format') == 'csv' else result
    projects = [report(db, actor, p, cadence, day, a.get('team',False), credential)
                for p in sorted(set(actor.project_ids).intersection(credential.project_ids))
                if not a.get('team') or manager(db, actor, p)]
    return _report_csv(projects, cadence, day) if a.get('format') == 'csv' else dict(projects=projects)
