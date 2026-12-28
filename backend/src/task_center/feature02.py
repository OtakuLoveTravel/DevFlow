"""Private workbench HTTP and MCP adapters."""
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator
from task_center.quick_capture import suggest

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.models import AuditEvent, FieldTemplate, TaskEvent, User
from task_center.services import TaskService
from task_center.today_plan import Preferences, capture_work, delivery_turn, get_today_plan, notes, once, owned_note, today

router = APIRouter(prefix='/api/v1/today', tags=['今日计划'])
Id = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=128)]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)


class Capture(Input):
    request_id: Id
    text: str = Field(min_length=1,max_length=5000)
    remind_at: AwareDatetime | None = None
    day: date | None = None


class Update(Input):
    request_id: Id
    version: int = Field(ge=0,strict=True)
    day: date | None = None
    waiting: str = Field(default='',max_length=150)
    remind_at: AwareDatetime | None = None


class NoteEdit(Update):
    note_id: Id
    done: bool | None = None
    text: str | None = Field(default=None,min_length=1,max_length=5000)


class PlanEdit(Update):
    day: date
    focus: list[Id] | None = Field(default=None,max_length=3)
    task_id: Id | None = None
    task_version: int | None = Field(default=None,strict=True,ge=1)
    defer_until: date | None = None
    purpose: Literal['personal','development','delivery','ai','projects','skip'] | None = None


class Draft(Input):
    project_id: Id
    owner_team_id: Id
    template_id: Id | None = None
    template_version: int | None = Field(default=None,strict=True,ge=1)
    title: str = Field(min_length=1,max_length=300)
    type: Id
    priority: Id = 'normal'
    assignee_id: Id | None = None
    acceptor_id: Id | None = None
    due_date: date | None = None
    description: str = Field(default='',max_length=10000)
    acceptance_criteria: str = Field(default='',max_length=5000)
    fields: dict[str,str] = Field(default_factory=dict,max_length=10)


class Batch(Input):
    request_id: Id
    tasks: list[Draft] = Field(min_length=1,max_length=20)
    confirmed: Literal[True]
    note_id: Id | None = None
    version: int | None = Field(default=None,strict=True)

    @field_validator('confirmed', mode='before')
    @classmethod
    def check_confirmation(cls, value):
        if value is not True:
            raise ValueError("Explicit confirmation required")
        return value


@router.get('/plan')
def plan(response:Response,day:date|None=None,actor=Depends(get_principal),db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return dict(user_id=actor.id,**get_today_plan(db,actor,day or today()))


@router.get('/export')
def export(actor=Depends(get_principal),db=Depends(get_db)):
    pref = db.get(Preferences,actor.id)
    return JSONResponse(dict(notes=notes(db,actor),days=pref.days if pref else {},
                             overrides=pref.overrides if pref else {}),
                        headers={'Content-Disposition':'attachment; filename="personal-plan.json"',
                                 'Cache-Control':'no-store'})


@router.post('/capture')
def capture(data:Capture,actor=Depends(get_principal),db=Depends(get_db)):
    return capture_work(db,actor,**data.model_dump(mode='json'))


@router.post('/note')
def edit(data:NoteEdit,actor=Depends(get_principal),db=Depends(get_db)):
    def apply():
        note = owned_note(db,actor,data.note_id,data.version)
        for key,value in data.model_dump(mode='json',exclude_unset=True).items():
            if key in ('waiting','remind_at') or (key in ('text','day') and value):
                setattr(note,key,value)
        if data.done is not None:
            note.completed = today().isoformat() if data.done else None
        note.version += 1
        return {'version':note.version}
    return once(db,actor,'edit',data.model_dump(mode='json',exclude_unset=True),apply)


@router.post('/preferences')
def preferences(data:PlanEdit,actor=Depends(get_principal),db=Depends(get_db)):
    def apply():
        pref = db.get(Preferences,actor.id)
        if data.version != (pref.version if pref else 0):
            raise AppError('VERSION_CONFLICT','计划已更新，请刷新',409)
        if not pref:
            pref = Preferences(user_id=actor.id,version=0,days={},overrides={})
            db.add(pref)
        if data.purpose:
            pref.purpose = data.purpose
        if data.focus is not None or data.task_id:
            current = get_today_plan(db,actor,data.day)
            items = [x for k in ('running','review','waiting','notes') for x in current[k]]
            if data.focus is not None:
                if len(set(data.focus))!=len(data.focus) or not set(data.focus)<={x['id'] for x in items}:
                    raise AppError('VALIDATION_ERROR','请选择当前计划中的不同项目',422)
                pref.days = {**pref.days,data.day.isoformat():data.focus}
            if data.task_id:
                task = next((x for x in items+current['later'] if 'number' in x and x['id']==data.task_id), None)
                if task is None:
                    raise AppError('NOT_FOUND','任务不可用',404)
                if data.task_version is not None and data.task_version != task['version']:
                    raise AppError('VERSION_CONFLICT','任务已变更，请刷新后再操作',409)
                updates = dict(pref.overrides.get(data.task_id,{}))
                for k,v in data.model_dump(mode='json',exclude_unset=True).items():
                    if k in ('waiting','remind_at','defer_until'):
                        key = 'day' if k=='defer_until' else k
                        updates[key] = v or ''
                        updates['_'+key+'_turn'] = delivery_turn(task)
                pref.overrides = {**pref.overrides,data.task_id:updates}
        pref.version += 1
        return {'version':pref.version}
    return once(db,actor,'preferences',data.model_dump(mode='json',exclude_unset=True),apply)


def choices(db,actor,project_id):
    from task_center.workbench import form_options
    service = TaskService(db,actor)
    if not service.can_create_tasks(project_id):
        raise AppError('FORBIDDEN','无权在该项目建单',403)
    return form_options(db,SimpleNamespace(task_types=[]),replace(actor,project_ids=[project_id]),project_id)


@router.get('/options/{project_id}')
def options(project_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    return choices(db,actor,project_id)


@router.post('/drafts')
def drafts(data:Batch,actor=Depends(get_principal),db=Depends(get_db)):
    from task_center.task_types import MATERIAL_FIELDS
    service = TaskService(db,actor)
    def save():
        note = owned_note(db,actor,data.note_id,data.version) if data.note_id else None
        if note and (note.converted or len(data.tasks)!=1):
            raise AppError('ALREADY_CONVERTED','一条速记只能转一条草稿',409)
        ids = []
        for task in data.tasks:
            opts = choices(db,actor,task.project_id)
            for field,group in [('assignee_id','members'),('acceptor_id','members'),
                                ('owner_team_id','teams'),('type','types')]:
                value = getattr(task,field)
                if value and value not in {x['id'] for x in opts[group]}:
                    raise AppError('VALIDATION_ERROR','请核对项目选项',422)
            if set(task.fields)-set(MATERIAL_FIELDS[task.type]):
                raise AppError('VALIDATION_ERROR','模板字段无效',422)
            template = db.get(FieldTemplate,task.template_id) if task.template_id else None
            if task.template_id and (not template or template.type!=task.type or template.version!=task.template_version):
                raise AppError('VERSION_CONFLICT','模板已更新，请核对后重试',409)
            values = task.model_dump(mode='json',exclude_none=True,exclude={'template_id','template_version'})
            ids.append(service.create_task(values)['id'])
            if template:
                db.add(AuditEvent(actor_id=actor.id,action='task.apply_template',
                                  details=dict(task_id=ids[-1],template_id=template.id,version=template.version)))
        if note:
            note.converted = ids[0]
            note.version += 1
        return {'ids':ids}
    result = once(db,actor,'drafts',data.model_dump(mode='json'),save)
    return {'items':[{k:item[k] for k in ('id','number','title','status')}
                     for item in (service.get_task(i) for i in result['ids'])]}


class Reply(Input):
    request_id: Id
    expected_version: int = Field(strict=True,gt=0)
    text: str = Field(min_length=1,max_length=2000)


@router.post('/reply/{task_id}')
def reply(task_id:Id,data:Reply,actor=Depends(get_principal),db=Depends(get_db)):
    service = TaskService(db,actor)
    def save():
        item = service.get_task(task_id)
        if item['version'] != data.expected_version:
            raise AppError('VERSION_CONFLICT','任务已更新，请重新核对',409)
        if item['status'] not in ('todo','in_progress','pending_review') or actor.id not in {
            item['created_by'],item['assignee_id'],item['acceptor_id'],*item['owner_ids'],*item['collaborator_ids']}:
            raise AppError('FORBIDDEN','仅当前任务参与人可回复',403)
        db.add(TaskEvent(actor_id=actor.id,task_id=task_id,action='reply',details={'note':data.text}))
        db.add(AuditEvent(actor_id=actor.id,action='task.reply',details={'task_id':task_id}))
        return {'ids':[task_id]}
    return once(db,actor,'reply',{**data.model_dump(),'task':task_id},save)


class DuplicateCheck(Input):
    project_id: Id
    titles: list[Annotated[str,Field(min_length=1,max_length=300)]] = Field(min_length=1,max_length=20)


@router.post('/duplicates')
def duplicates(data:DuplicateCheck,actor=Depends(get_principal),db=Depends(get_db)):
    from sqlalchemy import func, select
    from task_center.models import Task
    from task_center.services import recycled
    service = TaskService(db,actor)
    choices(db,actor,data.project_id)
    rows = db.scalars(select(Task).where(
        Task.project_id==data.project_id,
        func.lower(func.trim(Task.title)).in_([func.lower(t) for t in data.titles])))
    return [dict(id=t.id,number=t.number) for t in rows if not recycled(t) and service.can_access(t)]


class Suggest(Input):
    project_id: Id
    text: str = Field(min_length=1,max_length=10000)


@router.post('/suggest')
def preview(data:Suggest,actor=Depends(get_principal),db=Depends(get_db)):
    return suggest(db,actor,choices(db,actor,data.project_id),data.text)


MCP_SCHEMAS = {
    'suggest_task_draft':Suggest.model_json_schema(),
    'get_started':dict(type='object',properties={},additionalProperties=False),
    'capture_work':Capture.model_json_schema(),
    'get_today_plan':dict(type='object',properties={
        'day':{'type':'string','format':'date'},'offset':{'type':'integer','minimum':0},
        'limit':{'type':'integer','minimum':1,'maximum':50}},
                          additionalProperties=False),
}
MCP_DESCRIPTIONS = {
    'suggest_task_draft':'按指定授权项目解析任务，核对缺项、重复、准确日期和同名成员。用 get_task_form_options 复核，确认后才可 create_task 或 draft_tasks。',
    'get_started':'查看插件本人授权、项目与首单引导。示例不创建任务。',
    'capture_work':'按本人明确要求保存私人速记。不得代他人记录或自动转团队。填写唯一 request_id。',
    'get_today_plan':'仅在本人要求时查看私人速记和授权项目今日工作。不得转入团队输出。日期按北京时间。',
}
MCP_SCOPES = dict.fromkeys(MCP_SCHEMAS,'workbench:read')
MCP_SCOPES['capture_work'] = 'tasks:create'
MCP_WRITES = {'capture_work'}


def check_access(db,credential,actor,name,a):
    from task_center.entrypoints.mcp.service import credential_expired
    user = db.get(User,actor.id)
    if (name not in MCP_SCHEMAS or actor.agent_id!=credential.id or credential.user_id!=actor.id
            or credential.created_by!=actor.id or not credential.active or credential_expired(credential)
            or not user or not user.active or user.must_change_password or user.role=='viewer'
            or 'workbench:read' not in credential.scopes or MCP_SCOPES[name] not in credential.scopes or MCP_SCOPES[name] not in actor.scopes):
        raise AppError('FORBIDDEN','个人计划需要本人授权的工作台凭证',403)


def execute(db,credential,actor,name,a):
    from task_center.workbench import form_options, workbench
    check_access(db,credential,actor,name,a)
    if name=='get_started':
        if not actor.project_ids:
            state, next_tool = 'no_project', None
        elif 'tasks:create' not in actor.scopes:
            state, next_tool = 'read_only', 'get_workbench'
        else:
            state, next_tool = 'empty', 'suggest_task_draft'
            for view in ('execute','review','created'):
                if workbench(db,actor,dict(view=view,limit=1),credential)['counts']['all']:
                    state = 'ready'
                    next_tool = 'get_workbench' if view=='created' else 'get_today_plan'
                    break
        return dict(state=state,web='/feature-02',example='缺陷 导出列顺序错误，明天，验收标准：与模板一致',
                    next_tool=next_tool)
    try:
        if name=='suggest_task_draft':
            data = Suggest.model_validate(a)
            return suggest(db,actor,form_options(db,credential,actor,data.project_id),data.text,credential)
        if name=='capture_work':
            return capture(Capture.model_validate(a),actor,db)
        day = date.fromisoformat(a['day']) if 'day' in a else today()
    except (ValueError,ValidationError,TypeError) as exc:
        raise AppError('VALIDATION_ERROR','请检查速记和日期格式',422) from exc
    result = get_today_plan(db,actor,day,credential)
    offset,limit = a.get('offset',0),a.get('limit',20)
    groups = ('notes','running','waiting','review','done','later')
    result['counts'] = {key:len(result[key]) for key in groups}
    result['next_offset'] = offset+limit if max(result['counts'].values())>offset+limit else None
    for key in groups:
        result[key] = result[key][offset:offset+limit]
    return result


@router.get('/offline.js',include_in_schema=False)
def offline():
    # No intercepted API requests, stored pages, credentials or background sync.
    return Response("""
self.addEventListener('fetch',event=>{
  const request=event.request;
  if(request.mode!=='navigate'||new URL(request.url).pathname!=='/feature-02')return;
  event.respondWith(fetch(request).catch(()=>new Response(
    '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DevFlow</title><h1>DevFlow</h1><p>离线中。联网登录后可恢复本标签页草稿。</p><p>Offline. Reconnect to restore this tab’s draft.</p><a href="/feature-02">重试 / Retry</a>',
    {headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'}}
  )));
});
""",media_type='application/javascript',headers={'Service-Worker-Allowed':'/feature-02'})
