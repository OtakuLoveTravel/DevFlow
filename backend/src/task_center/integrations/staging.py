"""助手建议的暂存、人工维护和显式确认；模型阶段不会写入 Task。"""
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.models import Task,User,Customer,ProjectMember,File,TaskDependency,Milestone
from task_center.services import TaskService
from task_center.integrations.records import AssistantDraft,AssistantDraftOperation,Conversation,now

FIELDS={'execution_mode','title','type','priority','project_id','owner_team_id','customer_id','assignee_id','acceptor_id','description','acceptance_criteria','deliverable','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','milestone_id','recommendation_id','owner_ids','collaborator_ids','dependency_ids','source_file_ids','template_file_ids'}

def authorize(db,actor,conversation):
    if not conversation or conversation.owner_id!=actor.id:raise AppError('NOT_FOUND','未找到会话',404)
    service=TaskService(db,actor)
    if conversation.project_id and not service.project_access(conversation.project_id):raise AppError('FORBIDDEN','会话项目授权已失效',403)
    return service

def validate_payload(db,actor,conversation,payload):
    svc=authorize(db,actor,conversation)
    data={k:v for k,v in payload.items() if k in FIELDS}
    if conversation.project_id:data['project_id']=conversation.project_id
    if conversation.owner_team_id:data['owner_team_id']=conversation.owner_team_id
    for key in ('project_id','owner_team_id','title'):
        if not data.get(key):raise AppError('VALIDATION_ERROR',f'缺少 {key}')
    svc._validate(data)
    if set(data.get('fields',{})) & {'source','_paused_from','_discarded_draft'}:raise AppError('FIELD_LOCKED','系统来源和状态字段不可修改',409)
    if data.get('milestone_id'):
        milestone=db.get(Milestone,data['milestone_id'])
        if not milestone or milestone.project_id!=data['project_id']:raise AppError('VALIDATION_ERROR','里程碑不属于该项目')
    prototype=Task(project_id=data['project_id'],owner_team_id=data['owner_team_id'])
    if not svc.can_create_tasks(prototype.project_id):raise AppError('FORBIDDEN','无项目任务创建权限',403)
    svc._members(prototype,data)
    for key in ('owner_ids','collaborator_ids'):
        values=data.get(key,[])
        if not isinstance(values,list) or len(values)>100 or any(not isinstance(x,str) for x in values):raise AppError('VALIDATION_ERROR','成员编号格式无效')
        for ident in values:
            user=db.get(User,ident)
            member=db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==prototype.project_id,ProjectMember.user_id==ident))
            if not user or not user.active or not member:raise AppError('VALIDATION_ERROR','成员未获项目授权')
    for key,kind in [('source_file_ids','source'),('template_file_ids','template')]:
        values=data.get(key,[])
        if not isinstance(values,list) or len(values)>20:raise AppError('VALIDATION_ERROR','附件编号格式无效')
        for ident in values:
            file=db.get(File,ident)
            if not file or not file.ready or file.kind!=kind or not svc.file_access(file):raise AppError('VALIDATION_ERROR','附件不可访问')
    if len(set(data.get('source_file_ids',[])+data.get('template_file_ids',[])))>20:raise AppError('QUOTA_EXCEEDED','单任务最多20个附件')
    dependencies=data.get('dependency_ids',[])
    if not isinstance(dependencies,list) or len(dependencies)>100:raise AppError('VALIDATION_ERROR','依赖编号格式无效')
    for ident in dependencies:
        dependency=db.get(Task,ident) if isinstance(ident,str) else None
        if not dependency or dependency.project_id!=prototype.project_id or not svc.can_access(dependency):raise AppError('VALIDATION_ERROR','依赖必须是可访问的同项目任务')
    return data

def draft_dict(db,row,actor):
    if row.materialized_task_id:
        # 已确认卡片必须读取真实任务的当前权限、状态与版本，不能回显旧暂存载荷。
        task=TaskService(db,actor).get_task(row.materialized_task_id)
        task.pop('draft_id',None)
        return {**task,'staged':False,'assistant_draft_id':row.id,'materialized_task_id':row.materialized_task_id}
    data=dict(row.payload or {})
    names={u.id:u.name for u in db.scalars(select(User).where(User.id.in_(set(data.get('owner_ids',[])+[data.get('assignee_id')]))))}
    customer=db.get(Customer,data['customer_id']) if data.get('customer_id') else None
    return {**data,'id':row.id,'draft_id':row.id,'staged':True,'status':'staged','version':row.version,'locked_fields':row.locked_fields,'materialized_task_id':row.materialized_task_id,'owner_names':[names[i] for i in data.get('owner_ids',[]) if i in names],'assignee_name':names.get(data.get('assignee_id')),'customer_name':customer.name if customer else None,'created_by':db.get(Conversation,row.conversation_id).owner_id,'created_at':row.created_at,'updated_at':row.updated_at,'start_date_on_confirmation':True}

def list_staged(db,actor,conversation):
    authorize(db,actor,conversation)
    result=[]
    for row in db.scalars(select(AssistantDraft).where(AssistantDraft.conversation_id==conversation.id).order_by(AssistantDraft.created_at)):
        try:result.append(draft_dict(db,row,actor))
        except AppError as error:
            if row.materialized_task_id and error.code in ('NOT_FOUND','FORBIDDEN'):continue
            raise
    return result

def stage_one(db,actor,conversation,run,source_key,payload,target_id=None):
    authorize(db,actor,conversation)
    operation=db.get(AssistantDraftOperation,source_key)
    if operation:
        prior=db.get(AssistantDraft,operation.draft_id)
        if not prior or prior.conversation_id!=conversation.id or (target_id and target_id!=prior.id):raise AppError('FORBIDDEN','幂等来源不属于当前建议',403)
        return draft_dict(db,prior,actor)
    row=db.get(AssistantDraft,target_id) if target_id else db.scalar(select(AssistantDraft).where(AssistantDraft.source_key==source_key))
    if target_id and not row:raise AppError('NOT_FOUND','仅可修改本会话尚未确认的建议',404)
    if row and row.conversation_id!=conversation.id:raise AppError('FORBIDDEN','建议不属于当前会话',403)
    if row and row.materialized_task_id:raise AppError('DRAFT_CONFIRMED','建议已确认，请生成新建议并再次人工确认',409)
    merged={**(row.payload if row else {}),**{k:v for k,v in payload.items() if k in FIELDS and (not row or k not in (row.locked_fields or []))}}
    if not row or (conversation.customer_id is not None and 'customer_id' not in (row.locked_fields or [])):merged['customer_id']=conversation.customer_id
    merged.setdefault('owner_ids',[actor.id]);merged.setdefault('assignee_id',None);merged.setdefault('collaborator_ids',[])
    if not merged.get('acceptor_id') and merged.get('owner_ids'):merged['acceptor_id']=merged['owner_ids'][0]
    data=validate_payload(db,actor,conversation,merged)
    if row:
        if row.payload!=data:row.payload=data;row.version+=1;row.updated_at=now()
    else:row=AssistantDraft(conversation_id=conversation.id,source_key=source_key,payload=data,locked_fields=[]);db.add(row)
    db.flush()
    db.add(AssistantDraftOperation(source_key=source_key,draft_id=row.id));db.flush()
    return draft_dict(db,row,actor)

def edit_staged(db,actor,row,patch,version):
    conversation=db.get(Conversation,row.conversation_id);authorize(db,actor,conversation)
    if actor.agent_id:raise AppError('FORBIDDEN','人工维护接口禁止Agent使用',403)
    if row.materialized_task_id:raise AppError('DRAFT_CONFIRMED','建议已经确认，请在任务详情维护',409)
    if not isinstance(version,int) or isinstance(version,bool) or version!=row.version:raise AppError('VERSION_CONFLICT','建议已变化，请刷新',409)
    if set(patch)-FIELDS:raise AppError('VALIDATION_ERROR','包含不支持的字段')
    row.payload=validate_payload(db,actor,conversation,{**row.payload,**patch})
    row.locked_fields=sorted(set(row.locked_fields or [])|set(patch));row.version+=1;row.updated_at=now();db.flush()
    return draft_dict(db,row,actor)

def confirm_staged(db,actor,row,version):
    conversation=db.get(Conversation,row.conversation_id);svc=authorize(db,actor,conversation)
    if actor.agent_id:raise AppError('FORBIDDEN','仅可人工确认创建任务',403)
    if row.materialized_task_id:return {'draft_id':row.id,'task':svc.get_task(row.materialized_task_id),'already_confirmed':True}
    if not isinstance(version,int) or isinstance(version,bool) or version!=row.version:raise AppError('VERSION_CONFLICT','建议已变化，请刷新后确认',409)
    from datetime import datetime
    from zoneinfo import ZoneInfo
    data=dict(row.payload)
    data['start_date']=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    if not data.get('owner_ids'):data['owner_ids']=[actor.id]
    if not data.get('acceptor_id'):data['acceptor_id']=data['owner_ids'][0]
    data=validate_payload(db,actor,conversation,data)
    result=svc.create_task(data)
    row.materialized_task_id=result['id'];row.version+=1;row.updated_at=now();db.flush()
    return {'draft_id':row.id,'task':result,'already_confirmed':False}


def migrate_legacy_drafts(db,actor,conversation_id,task_ids):
    """显式、整批迁回误写草稿；调用方备份并提交，原件文件不删除。"""
    from sqlalchemy import delete
    from task_center.core.database import Base
    from task_center.models import AuditEvent
    from task_center.integrations.records import DraftMeta,DraftRevision,Notification
    conversation=db.get(Conversation,conversation_id);svc=authorize(db,actor,conversation)
    if actor.agent_id:raise AppError('FORBIDDEN','仅人工可迁回建议',403)
    if not isinstance(task_ids,list) or not task_ids or len(set(task_ids))!=len(task_ids):raise AppError('VALIDATION_ERROR','需明确唯一任务编号')
    cleanup=('task_owners','task_collaborators','task_dependencies','task_files','task_events','task_plan_versions','date_efforts')
    prepared=[]
    for ident in task_ids:
        task=db.get(Task,ident);meta=db.scalar(select(DraftMeta).where(DraftMeta.task_id==ident,DraftMeta.conversation_id==conversation.id))
        if not task or not meta or task.status!='draft' or task.progress or task.completed_at or task.actual_start_at or task.accepted_at or task.source_row or task.source_batch_id:raise AppError('UNSAFE_MIGRATION','仅可迁回本会话尚未执行的助手草稿',409)
        svc.get_task(task.id)
        if db.scalar(select(Notification.id).where(Notification.task_id==task.id)):raise AppError('UNSAFE_MIGRATION','草稿已关联通知，不可迁回',409)
        archive={'task':{c.name:getattr(task,c.name) for c in Task.__table__.columns},'draft_meta':{c.name:getattr(meta,c.name) for c in DraftMeta.__table__.columns},'rows':{}}
        for table in Base.metadata.sorted_tables:
            refs=[c for c in table.columns if any(fk.target_fullname=='tasks.id' for fk in c.foreign_keys)]
            for column in refs:
                rows=[dict(row) for row in db.execute(select(table).where(column==ident)).mappings()]
                if not rows:continue
                if table.name=='files':
                    archive['rows'][table.name]=rows;continue
                if table.name not in cleanup or (table.name=='task_dependencies' and column.name!='task_id'):raise AppError('UNSAFE_MIGRATION','草稿已有执行、引用或租约记录，禁止迁回',409)
                if table.name=='task_events' and any(row['action'] not in ('create','update','edit') for row in rows):raise AppError('UNSAFE_MIGRATION','草稿已有业务动作，禁止迁回',409)
                archive['rows'][table.name]=rows
        revisions=[{c.name:getattr(r,c.name) for c in DraftRevision.__table__.columns} for r in db.scalars(select(DraftRevision).where(DraftRevision.task_id==ident))]
        archive['revisions']=revisions
        payload={k:v for k,v in svc.task_dict(task).items() if k in FIELDS}
        payload['source_file_ids']=list(dict.fromkeys(payload.get('source_file_ids',[])+[r['file_id'] for r in archive['rows'].get('task_files',[]) if db.get(File,r['file_id']).kind=='source']))
        existing=db.scalar(select(AssistantDraft).where(AssistantDraft.source_key==meta.source_key))
        if existing:raise AppError('UNSAFE_MIGRATION','来源已存在暂存建议，禁止覆盖',409)
        prepared.append((task,meta,payload,archive))
    for task,meta,payload,archive in prepared:
        row=AssistantDraft(conversation_id=conversation.id,source_key=meta.source_key,payload=payload,locked_fields=list(meta.locked_fields or []),legacy_archive=archive);db.add(row)
        db.flush();db.add(AssistantDraftOperation(source_key=meta.source_key,draft_id=row.id))
        for table_name in cleanup:
            table=Base.metadata.tables[table_name]
            db.execute(delete(table).where(table.c.task_id==task.id))
        for file in db.scalars(select(File).where(File.task_id==task.id)):file.task_id=None
        db.execute(delete(DraftRevision).where(DraftRevision.task_id==task.id));db.delete(meta);db.flush();db.delete(task)
        db.add(AuditEvent(actor_id=actor.id,action='assistant.legacy.stage',details={'conversation_id':conversation.id,'old_task_id':task.id,'draft_id':row.id}))
    db.flush();return {'migrated':len(prepared)}
