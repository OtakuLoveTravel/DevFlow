"""入口无关的业务用例：Web、MCP、对话草稿共享权限和状态规则。"""
from datetime import date, datetime, timezone
from urllib.parse import urlparse
from sqlalchemy import select, update, func, or_
from task_center.models import (User, Team, TeamMember, Project, ProjectMember, ProjectTeam, Task,
    TaskCollaborator, TaskDependency, WorkLog, Delivery, TaskReview, TaskEvent, PlanVersion,
    File, Milestone, Availability, AuditEvent, now, uid)
from task_center.core.errors import AppError

TYPES = {"requirement", "bug", "development", "document"}
PRIORITIES = {"low", "normal", "high", "urgent"}

def serialize(model):
    return {c.name: getattr(model, c.name) for c in model.__table__.columns}

def check_date(value, name):
    if value:
        try: date.fromisoformat(value)
        except (TypeError, ValueError): raise AppError("VALIDATION_ERROR", f"{name} 必须为 YYYY-MM-DD")

class TaskService:
    def __init__(self, db, actor): self.db, self.actor = db, actor

    def finish(self):
        if self.db.info.get("defer_commit"): self.db.flush()
        else: self.db.commit()

    def team_ids(self):
        return list(self.db.scalars(select(TeamMember.team_id).where(TeamMember.user_id == self.actor.id)))

    def get_visible_projects(self):
        q=select(Project)
        if self.actor.agent_id:
            q=q.where(Project.id.in_(self.actor.project_ids))
        elif self.actor.role != "admin":
            ids=select(ProjectMember.project_id).where(ProjectMember.user_id==self.actor.id)
            q=q.where(Project.id.in_(ids))
        return [serialize(p) for p in self.db.scalars(q)]

    def project_access(self, project_id):
        if not self.db.get(Project,project_id): return False
        if self.actor.agent_id and project_id not in self.actor.project_ids: return False
        if self.actor.role=="admin": return True
        return bool(self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==project_id,ProjectMember.user_id==self.actor.id)))

    def manages(self, task):
        if self.actor.agent_id: return False
        if self.actor.role=="admin": return True
        pm=self.db.scalar(select(ProjectMember).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==self.actor.id))
        tm=self.db.scalar(select(TeamMember).where(TeamMember.team_id==task.owner_team_id,TeamMember.user_id==self.actor.id))
        return bool((pm and pm.role=="manager") or (pm and tm and tm.role=="manager"))

    def can_access(self, task, write=False):
        if not task or not self.project_access(task.project_id): return False
        if self.manages(task): return True
        collaborator=bool(self.db.scalar(select(TaskCollaborator.id).where(TaskCollaborator.task_id==task.id,TaskCollaborator.user_id==self.actor.id)))
        if task.status=="draft":
            return task.created_by==self.actor.id and (not self.actor.agent_id or "tasks:create" in self.actor.scopes)
        if write: return task.assignee_id==self.actor.id or collaborator
        return task.assignee_id==self.actor.id or task.acceptor_id==self.actor.id or collaborator

    def _load(self, task_id, write=False):
        task=self.db.get(Task,task_id)
        if not self.can_access(task,write): raise AppError("NOT_FOUND","任务不存在或无权访问",404)
        return task

    def task_dict(self, task):
        data=serialize(task)
        data['collaborator_ids']=list(self.db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task.id)))
        data['dependency_ids']=list(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==task.id)))
        data['template_file_ids']=list(self.db.scalars(select(File.id).where(File.task_id==task.id,File.kind=='template')))
        data['plan_versions']=[serialize(p) for p in self.db.scalars(select(PlanVersion).where(PlanVersion.task_id==task.id).order_by(PlanVersion.version))]
        data['missing_fields']=[k for k in ('assignee_id','acceptor_id','acceptance_criteria') if not getattr(task,k)]
        actions=[]
        if self.manages(task):
            if task.status=='draft': actions+=['publish','edit']
            if task.status not in ('accepted','cancelled'): actions+=['reassign','reschedule','cancel']
        if self.can_access(task,True) and task.status!='draft':
            if task.status=='todo':actions+=['start']
            if task.status in ('todo','in_progress'):actions+=['progress','worklog']
            if task.status=='in_progress':actions+=['submit']
        if not self.actor.agent_id and (self.manages(task) or task.acceptor_id==self.actor.id) and task.status=='pending_review':actions+=['accept','reject']
        if not self.actor.agent_id and self.manages(task) and task.status=='accepted':actions+=['release']
        data['allowed_actions']=actions
        data['assignee_name']=self.db.get(User,task.assignee_id).name if task.assignee_id and self.db.get(User,task.assignee_id) else ''
        data['project_name']=self.db.get(Project,task.project_id).name
        data['team_name']=self.db.get(Team,task.owner_team_id).name
        return data

    def get_task(self, task_id): return self.task_dict(self._load(task_id))

    def list_tasks(self, filters=None):
        filters=filters or {};q=select(Task).order_by(Task.created_at.desc(),Task.id.desc())
        project_ids=[p['id'] for p in self.get_visible_projects()]
        q=q.where(Task.project_id.in_(project_ids))
        for key,column in (('project_id',Task.project_id),('team_id',Task.owner_team_id),('status',Task.status),('type',Task.type)):
            if filters.get(key):
                value=filters[key];q=q.where(column.in_(value) if isinstance(value,list) else column==value)
        if filters.get('mine'):q=q.where(or_(Task.assignee_id==self.actor.id,Task.id.in_(select(TaskCollaborator.task_id).where(TaskCollaborator.user_id==self.actor.id))))
        if filters.get('q'):
            needle=str(filters['q'])[:200];q=q.where(or_(Task.title.contains(needle,autoescape=True),Task.number.contains(needle,autoescape=True)))
        if filters.get('updated_since'):q=q.where(Task.updated_at>=filters['updated_since'])
        return [self.task_dict(t) for t in self.db.scalars(q) if self.can_access(t)]

    def _validate(self, data):
        if 'title' in data and (not isinstance(data['title'],str) or not data['title'].strip() or len(data['title'])>300):raise AppError('VALIDATION_ERROR','标题须为1–300字')
        if 'type' in data and data['type'] not in TYPES:raise AppError('VALIDATION_ERROR','不支持的任务类型')
        if 'priority' in data and data['priority'] not in PRIORITIES:raise AppError('VALIDATION_ERROR','不支持的优先级')
        for key in ('start_date','due_date','test_date','review_date','release_date'):
            check_date(data.get(key),key)
        if data.get('start_date') and data.get('due_date') and data['start_date']>data['due_date']:raise AppError('VALIDATION_ERROR','完成日期不能早于开始日期')
        for key in ('estimated_minutes','progress'):
            if key in data and (isinstance(data[key],bool) or not isinstance(data[key],int) or data[key]<0 or data[key]>(100 if key=='progress' else 1000000)):raise AppError('VALIDATION_ERROR',f'{key} 超出范围')
        if 'fields' in data and not isinstance(data['fields'],dict):raise AppError('VALIDATION_ERROR','类型字段必须为对象')

    def _members(self, task, data):
        for key in ('assignee_id','acceptor_id'):
            member_id=data.get(key,getattr(task,key,None))
            if member_id:
                user=self.db.get(User,member_id)
                pm=self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==member_id))
                if not user or not user.active or (user.role!='admin' and not pm):raise AppError('VALIDATION_ERROR',f'{key} 必须是获准项目的有效成员')
        if not self.db.scalar(select(ProjectTeam.id).where(ProjectTeam.project_id==task.project_id,ProjectTeam.team_id==task.owner_team_id)):raise AppError('VALIDATION_ERROR','主责团队未获项目授权')

    def _event(self,task,action,details=None):
        payload=dict(details or {})
        if self.actor.agent_id:payload['agent_id']=self.actor.agent_id
        self.db.add(TaskEvent(task_id=task.id,actor_id=self.actor.id,action=action,details=payload))
        self.db.add(AuditEvent(actor_id=self.actor.agent_id or self.actor.id,action='task.'+action,details={'task_id':task.id,**payload}))

    def _mutate(self, task, version, values):
        if not isinstance(version,int) or isinstance(version,bool):raise AppError('VALIDATION_ERROR','必须提供 expected_version')
        old=self.task_dict(task)
        result=self.db.execute(update(Task).where(Task.id==task.id,Task.version==version).values(**values,version=version+1,updated_at=now()).execution_options(synchronize_session=False))
        if result.rowcount!=1:
            self.db.rollback();raise AppError('VERSION_CONFLICT','任务已被更新，请刷新后重试',409,{'current_version':self.db.get(Task,task.id).version})
        self.db.refresh(task)
        return old

    def create_task(self,data):
        self._validate(data)
        for key in ('project_id','owner_team_id','title'):
            if not data.get(key):raise AppError('VALIDATION_ERROR',f'缺少 {key}')
        if not self.project_access(data['project_id']):raise AppError('FORBIDDEN','无项目权限',403)
        prototype=Task(project_id=data['project_id'],owner_team_id=data['owner_team_id'])
        if not self.actor.agent_id and not self.manages(prototype):raise AppError('FORBIDDEN','需要项目管理权限',403)
        if self.actor.agent_id and 'tasks:create' not in self.actor.scopes:raise AppError('FORBIDDEN','无新增草稿权限',403)
        permitted={'title','type','priority','project_id','owner_team_id','assignee_id','acceptor_id','description','acceptance_criteria','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','milestone_id'}
        task=Task(id=uid(),number='TC-'+uid()[:10].upper(),created_by=self.actor.id,**{k:v for k,v in data.items() if k in permitted})
        self._members(task,data)
        if task.milestone_id:
            milestone=self.db.get(Milestone,task.milestone_id)
            if not milestone or milestone.project_id!=task.project_id:raise AppError('VALIDATION_ERROR','里程碑不属于该项目')
        self.db.add(task);self.db.flush();self._relations(task,data);self._event(task,'create')
        self.finish();return self.task_dict(task)

    def _relations(self, task, data):
        if 'template_file_ids' in data:
            if task.status!='draft':raise AppError('INVALID_TRANSITION','发布后模板版本固定')
            for ident in data['template_file_ids']:
                file=self.db.get(File,ident)
                if not file or file.kind!='template' or file.created_by!=self.actor.id or file.task_id not in (None,task.id):raise AppError('VALIDATION_ERROR','模板文件无效或无权关联')
                file.task_id=task.id
        for key,model,field in [('collaborator_ids',TaskCollaborator,'user_id'),('dependency_ids',TaskDependency,'depends_on_id')]:
            if key not in data:continue
            ids=data[key]
            if not isinstance(ids,list) or len(ids)>100:raise AppError('VALIDATION_ERROR',f'{key} 格式或数量错误')
            self.db.query(model).filter(model.task_id==task.id).delete()
            for ident in set(ids):
                if key=='collaborator_ids':
                    if not self.db.scalar(select(ProjectMember.id).where(ProjectMember.project_id==task.project_id,ProjectMember.user_id==ident)):raise AppError('VALIDATION_ERROR','协作者未获项目授权')
                else:
                    dep=self.db.get(Task,ident)
                    if not dep or dep.project_id!=task.project_id or dep.id==task.id:raise AppError('VALIDATION_ERROR','依赖必须是同项目的其他任务')
                    seen=set();pending=[ident]
                    while pending:
                        cur=pending.pop()
                        if cur==task.id:raise AppError('VALIDATION_ERROR','任务依赖不能形成循环')
                        if cur in seen:continue
                        seen.add(cur);pending.extend(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==cur)))
                self.db.add(model(task_id=task.id,**{field:ident}))

    def update_task(self,task_id,data):
        task=self._load(task_id,True);self._validate(data)
        if task.status=='draft':
            permitted={'title','type','priority','assignee_id','acceptor_id','description','acceptance_criteria','estimated_minutes','start_date','due_date','test_date','review_date','release_date','require_file','fields','milestone_id'}
        else:
            permitted={'description','fields'}
            if not self.actor.agent_id:raise AppError('INVALID_TRANSITION','已发布任务请使用专用操作调整')
        illegal=set(data)-permitted-{'expected_version','collaborator_ids','dependency_ids','template_file_ids'}
        if illegal:raise AppError('VALIDATION_ERROR','不允许修改字段',details={'fields':sorted(illegal)})
        if task.status!='draft' and ('collaborator_ids' in data or 'dependency_ids' in data):raise AppError('FORBIDDEN','不能修改已发布任务的协作范围',403)
        self._members(task,data)
        self._mutate(task,data.get('expected_version'),{k:v for k,v in data.items() if k in permitted})
        self._relations(task,data);self._event(task,'edit');self.finish();return self.task_dict(task)

    def _notify(self,task,action,recipients=None):
        from task_center.extended import enqueue_notification
        enqueue_notification(self.db,task,action,recipients)

    def action(self,task_id,action,data):
        task=self._load(task_id);manager=self.manages(task)
        manage_actions={'publish','reassign','reschedule','cancel','release'}
        if action in manage_actions and not manager:raise AppError('FORBIDDEN','无管理操作权限',403)
        if action in {'accept','reject'}:
            if self.actor.agent_id or not (manager or task.acceptor_id==self.actor.id):raise AppError('FORBIDDEN','无验收权限',403)
        elif action not in manage_actions and not self.can_access(task,True):raise AppError('FORBIDDEN','无任务执行权限',403)
        current=task.status;values={};details={};delivery=None
        if action=='publish':
            if current!='draft':raise AppError('INVALID_TRANSITION','只有草稿可以发布')
            missing=[k for k in ('assignee_id','acceptor_id','acceptance_criteria') if not getattr(task,k)]
            if missing:raise AppError('VALIDATION_ERROR','请先补充发布必填项',details={'missing_fields':missing})
            self._members(task,{})
            values={'status':'todo'}
        elif action=='start':
            if current!='todo':raise AppError('INVALID_TRANSITION','只有待开始任务可以开始')
            deps=list(self.db.scalars(select(TaskDependency.depends_on_id).where(TaskDependency.task_id==task.id)))
            if any(self.db.get(Task,d).status!='accepted' for d in deps):raise AppError('DEPENDENCY_BLOCKED','前置任务尚未验收',409)
            values={'status':'in_progress'}
        elif action=='progress':
            if current not in ('todo','in_progress'):raise AppError('INVALID_TRANSITION','当前任务不可更新进度')
            self._validate(data);values={k:data[k] for k in ('progress','blocked_reason','blocked_until') if k in data}
            details={'note':str(data.get('note',''))[:10000]}
        elif action=='reassign':
            if current in ('accepted','cancelled','draft'):raise AppError('INVALID_TRANSITION','当前任务不可改派')
            if not data.get('reason') or not data.get('assignee_id'):raise AppError('VALIDATION_ERROR','改派须提供新负责人和原因')
            self._members(task,data);values={'assignee_id':data['assignee_id']};details={'old_assignee_id':task.assignee_id,'reason':data['reason']}
        elif action=='reschedule':
            if current in ('accepted','cancelled','draft'):raise AppError('INVALID_TRANSITION','当前任务不可延期')
            if not data.get('reason'):raise AppError('VALIDATION_ERROR','调整计划须说明原因')
            self._validate(data);values={k:data[k] for k in ('start_date','due_date','test_date','review_date','release_date') if k in data};details={'reason':data['reason']}
            start=values.get('start_date',task.start_date);due=values.get('due_date',task.due_date)
            if start and due and start>due:raise AppError('VALIDATION_ERROR','完成日期不能早于开始日期')
        elif action=='cancel':
            if current in ('accepted','cancelled'):raise AppError('INVALID_TRANSITION','当前任务不可取消')
            if not data.get('reason'):raise AppError('VALIDATION_ERROR','取消须说明原因')
            values={'status':'cancelled'};details={'reason':data['reason']}
        elif action=='submit':
            if current!='in_progress':raise AppError('INVALID_TRANSITION','只有进行中任务可以送验')
            if not isinstance(data.get('summary'),str) or not data['summary'].strip():raise AppError('VALIDATION_ERROR','请填写交付说明')
            file_ids=data.get('file_ids',[])
            if not isinstance(file_ids,list) or len(file_ids)>20:raise AppError('VALIDATION_ERROR','产出文件列表无效')
            if task.require_file and not file_ids:raise AppError('REQUIRED_FILE_MISSING','必须上传交付文件后送验')
            for file_id in file_ids:
                file=self.db.get(File,file_id)
                if not file or file.task_id!=task.id or file.kind!='output' or not file.ready or not self.file_access(file):raise AppError('VALIDATION_ERROR','产出文件不属于当前任务或尚未就绪')
            work_ids=data.get('worklog_ids',[])
            for ident in work_ids:
                work=self.db.get(WorkLog,ident)
                if not work or work.task_id!=task.id or work.user_id!=self.actor.id:raise AppError('VALIDATION_ERROR','工时记录不属于当前执行人和任务')
            links=data.get('links',[])
            if not isinstance(links,list) or len(links)>100:raise AppError('VALIDATION_ERROR','交付链接格式错误')
            for link in links:
                url=link.get('url','') if isinstance(link,dict) else link
                if not isinstance(url,str) or urlparse(url).scheme not in ('http','https'):raise AppError('VALIDATION_ERROR','交付链接只支持 HTTP/HTTPS')
            version=(self.db.scalar(select(func.max(Delivery.version)).where(Delivery.task_id==task.id)) or 0)+1
            delivery=Delivery(id=uid(),task_id=task.id,version=version,summary=data['summary'],file_ids=file_ids,links=links,test_evidence=data.get('test_evidence',''),worklog_ids=work_ids,created_by=self.actor.id)
            values={'status':'pending_review','progress':100,'blocked_reason':'','blocked_until':None};details={'delivery_id':delivery.id,'delivery_version':version}
        elif action in ('accept','reject'):
            if current!='pending_review':raise AppError('INVALID_TRANSITION','只有待验收任务可以评审')
            delivery=self.db.scalar(select(Delivery).where(Delivery.task_id==task.id).order_by(Delivery.version.desc()))
            if not delivery:raise AppError('INVALID_TRANSITION','找不到交付版本')
            if data.get('delivery_id') and data['delivery_id']!=delivery.id:raise AppError('VERSION_CONFLICT','验收必须针对最新交付版本',409)
            if action=='reject' and not data.get('reason'):raise AppError('VALIDATION_ERROR','退回须说明原因')
            values={'status':'accepted','accepted_at':now()} if action=='accept' else {'status':'in_progress','progress':90}
            details={'delivery_id':delivery.id,'reason':data.get('reason','')}
        elif action=='release':
            if current!='accepted':raise AppError('INVALID_TRANSITION','仅对已验收任务登记上线')
            actual=data.get('actual_release_at') or now()
            try:datetime.fromisoformat(actual.replace('Z','+00:00'))
            except (ValueError,AttributeError,TypeError):raise AppError('VALIDATION_ERROR','实际上线时间格式无效')
            values={'actual_release_at':actual};details={'note':data.get('note','')}
        else:raise AppError('VALIDATION_ERROR','未知操作')
        old=self._mutate(task,data.get('expected_version'),values)
        if action in ('publish','reschedule'):
            seq=(self.db.scalar(select(func.max(PlanVersion.version)).where(PlanVersion.task_id==task.id)) or 0)+1
            self.db.add(PlanVersion(task_id=task.id,version=seq,start_date=task.start_date,due_date=task.due_date,reason=data.get('reason','初始发布计划')))
        if action=='submit':self.db.add(delivery)
        if action in ('accept','reject'):self.db.add(TaskReview(task_id=task.id,delivery_id=delivery.id,reviewer_id=self.actor.id,result=action,reason=data.get('reason','')))
        self._event(task,action,details)
        if action in ('publish','reject','reassign'):
            recipients=[old['assignee_id'],task.assignee_id] if action=='reassign' else None
            self._notify(task,action,recipients)
        self.finish();return self.task_dict(task)

    def log_work(self,task_id,data):
        task=self._load(task_id,True)
        if task.status not in ('todo','in_progress','pending_review'):raise AppError('INVALID_TRANSITION','当前状态不可登记工时')
        minutes=data.get('minutes')
        if not isinstance(minutes,int) or isinstance(minutes,bool) or not 1<=minutes<=1440:raise AppError('VALIDATION_ERROR','每日工时须为1–1440分钟')
        check_date(data.get('work_date'),'work_date')
        if not data.get('work_date'):raise AppError('VALIDATION_ERROR','缺少工时日期')
        current=self.db.scalar(select(func.sum(WorkLog.minutes)).where(WorkLog.user_id==self.actor.id,WorkLog.work_date==data['work_date'])) or 0
        if current+minutes>1440:raise AppError('VALIDATION_ERROR','当天总工时不能超过24小时')
        work=WorkLog(task_id=task.id,user_id=self.actor.id,work_date=data['work_date'],minutes=minutes,note=str(data.get('note',''))[:10000])
        self.db.add(work);self._event(task,'worklog',{'minutes':minutes,'work_date':data['work_date']});self.finish();return serialize(work)

    def list_worklogs(self,task_id):
        self._load(task_id)
        return [serialize(x) for x in self.db.scalars(select(WorkLog).where(WorkLog.task_id==task_id).order_by(WorkLog.work_date.desc()))]

    def list_events(self,task_id):
        self._load(task_id)
        return [serialize(x) for x in self.db.scalars(select(TaskEvent).where(TaskEvent.task_id==task_id).order_by(TaskEvent.created_at,TaskEvent.id))]

    def list_deliveries(self,task_id):
        self._load(task_id)
        rows=[]
        for x in self.db.scalars(select(Delivery).where(Delivery.task_id==task_id).order_by(Delivery.version.desc())):
            item=serialize(x);item['reviews']=[serialize(r) for r in self.db.scalars(select(TaskReview).where(TaskReview.delivery_id==x.id))];rows.append(item)
        return rows

    def file_access(self,file,write=False):
        if not file:return False
        if not file.task_id:return file.created_by==self.actor.id
        task=self.db.get(Task,file.task_id)
        if not self.can_access(task,write):return False
        if self.manages(task):return True
        if write:return task.status in ('todo','in_progress') and file.kind=='output'
        if file.kind=='source' and not file.shared:return False
        return True

    def recommend(self,data):
        project_id=data.get('project_id')
        if not self.project_access(project_id):raise AppError('FORBIDDEN','无项目权限',403)
        sample=Task(project_id=project_id,owner_team_id=data.get('owner_team_id'))
        if not self.manages(sample) and not self.actor.agent_id:raise AppError('FORBIDDEN','无职责推荐权限',403)
        skills=set(data.get('skills',[]));results=[]
        users=self.db.scalars(select(User).join(ProjectMember,ProjectMember.user_id==User.id).where(ProjectMember.project_id==project_id,User.active.is_(True),User.available.is_(True)))
        for user in users:
            day=data.get('due_date') or date.today().isoformat()
            if self.db.scalar(select(Availability.id).where(Availability.user_id==user.id,Availability.start_date<=day,Availability.end_date>=day)):continue
            active=list(self.db.scalars(select(Task).where(Task.assignee_id==user.id,Task.status.in_(['todo','in_progress','pending_review']))))
            load=sum(t.estimated_minutes for t in active);matched=skills & set(user.skills or [])
            conflicts=sum(1 for t in active if data.get('due_date') and t.due_date==data['due_date'])
            capacity=user.weekly_capacity or 1;score=len(matched)*30-(load/capacity)*10-conflicts*5
            results.append({'user_id':user.id,'name':user.name,'score':round(score,2),'skills':user.skills,'matched_skills':sorted(matched),'load_minutes':load,'weekly_capacity':user.weekly_capacity,'over_capacity':load+data.get('estimated_minutes',0)>capacity,'date_conflicts':conflicts,'reason':f'技能匹配{len(matched)}项；当前计划{load}分钟；到期冲突{conflicts}项'})
        results.sort(key=lambda x:(-x['score'],x['user_id']))
        for item in results:item['tied']=sum(1 for x in results if x['score']==item['score'])>1
        return results
