import hashlib
import secrets
import os
from datetime import datetime,timedelta,timezone
from fastapi import APIRouter,Depends,Request,Response,UploadFile,File as Upload,Form
from fastapi.responses import FileResponse
from sqlalchemy import select,or_
from task_center.core.database import get_db,DATA_DIR
from task_center.core.security import get_principal,principal_for_user,hash_password,verify_password,require_manager
from task_center.core.errors import AppError
from task_center.models import *
from task_center.services import TaskService,serialize,check_date
from task_center.files import save_upload,public_file

router=APIRouter(prefix='/api/v1')

def user_public(user):
    data=serialize(user);data.pop('password_hash',None);return data

def allowed_users(db,actor):
    if actor.role=='admin' and not actor.agent_id:return list(db.scalars(select(User)))
    projects=[p['id'] for p in TaskService(db,actor).get_visible_projects()]
    ids=select(ProjectMember.user_id).where(ProjectMember.project_id.in_(projects))
    return list(db.scalars(select(User).where(or_(User.id==actor.id,User.id.in_(ids)))))

def allowed_teams(db,actor):
    if actor.role=='admin':return list(db.scalars(select(Team)))
    ids=select(TeamMember.team_id).where(TeamMember.user_id==actor.id)
    return list(db.scalars(select(Team).where(Team.id.in_(ids))))

@router.post('/auth/login')
def login(data:dict,response:Response,request:Request,db=Depends(get_db)):
    email=str(data.get('email','')).lower().strip();password=data.get('password','')
    user=db.scalar(select(User).where(User.email==email))
    if not user or not user.active or not isinstance(password,str) or not verify_password(password,user.password_hash):raise AppError('INVALID_CREDENTIALS','邮箱或密码错误',401)
    token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24)
    db.add(WebSession(token_hash=hashlib.sha256(token.encode()).hexdigest(),user_id=user.id,csrf=csrf,expires_at=(datetime.now(timezone.utc)+timedelta(hours=12)).isoformat()));db.commit()
    response.set_cookie('tc_session',token,httponly=True,secure=request.url.scheme=='https',samesite='lax',max_age=43200,path='/')
    return {'user':user_public(user),'csrf_token':csrf}

@router.get('/auth/me')
def me(request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    token=request.cookies.get('tc_session','');session=db.scalar(select(WebSession).where(WebSession.token_hash==hashlib.sha256(token.encode()).hexdigest()))
    return {**user_public(db.get(User,actor.id)),'csrf_token':session.csrf}

@router.post('/auth/logout')
def logout(request:Request,response:Response,actor=Depends(get_principal),db=Depends(get_db)):
    token=request.cookies.get('tc_session','');db.query(WebSession).filter(WebSession.token_hash==hashlib.sha256(token.encode()).hexdigest()).delete();db.commit();response.delete_cookie('tc_session',path='/');return {'ok':True}

@router.post('/auth/email-verification/request')
def request_email_verification(actor=Depends(get_principal),db=Depends(get_db)):
    from task_center.integrations.mail import route_account,send_message
    user=db.get(User,actor.id)
    if user.email_verified:return {'verified':True}
    if user.email.endswith('.local') or user.email.endswith('@test'):raise AppError('EMAIL_NOT_DELIVERABLE','演示邮箱不能实际发信，请管理员建立真实邮箱账号')
    recent=db.scalar(select(EmailVerification).where(EmailVerification.user_id==actor.id).order_by(EmailVerification.expires_at.desc()))
    if recent and recent.expires_at>(datetime.now(timezone.utc)+timedelta(minutes=14)).isoformat():raise AppError('RATE_LIMITED','请一分钟后再请求验证',429)
    account=None
    for team_id in TaskService(db,actor).team_ids():
        candidate=route_account(db,team_id=team_id)
        if candidate and candidate.status=='active' and candidate.verified_at:account=candidate;break
    if account is None:raise AppError('MAIL_NOT_CONFIGURED','团队尚无已验证的可用发信账号，暂不能发送验证邮件',503)
    token=secrets.token_urlsafe(32)
    verification=EmailVerification(user_id=user.id,token_hash=hashlib.sha256(token.encode()).hexdigest(),expires_at=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat())
    # No DB write lock is held over SMTP. Insert the verification only after send succeeds.
    db.commit()
    send_message(account,user.email,'研发任务中心：验证收件邮箱','请在任务中心邮箱验证入口输入此验证码（15分钟有效）：\n'+token+'\n若非本人操作，请忽略。')
    db.add(verification);db.commit();return {'sent':True,'expires_in_seconds':900}

@router.post('/auth/email-verification/confirm')
def confirm_email_verification(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    token=data.get('token','')
    if not isinstance(token,str) or not 20<=len(token)<=100:raise AppError('VALIDATION_ERROR','邮箱验证码格式不正确')
    row=db.scalar(select(EmailVerification).where(EmailVerification.user_id==actor.id,EmailVerification.token_hash==hashlib.sha256(token.encode()).hexdigest()))
    if not row or row.expires_at<datetime.now(timezone.utc).isoformat():raise AppError('VALIDATION_ERROR','邮箱验证码错误或已过期')
    user=db.get(User,actor.id);user.email_verified=True;db.query(EmailVerification).filter(EmailVerification.user_id==actor.id).delete();db.commit();return {'verified':True}

@router.get('/bootstrap')
def bootstrap(actor=Depends(get_principal),db=Depends(get_db)):
    service=TaskService(db,actor);projects=service.get_visible_projects();ids=[p['id'] for p in projects]
    return {'user':user_public(db.get(User,actor.id)),'teams':[serialize(t) for t in allowed_teams(db,actor)],'projects':projects,'users':[user_public(u) for u in allowed_users(db,actor)],'templates':[serialize(t) for t in db.scalars(select(FieldTemplate))],'milestones':[serialize(x) for x in db.scalars(select(Milestone).where(Milestone.project_id.in_(ids)))]}

@router.get('/users')
def users(actor=Depends(get_principal),db=Depends(get_db)):return [user_public(u) for u in allowed_users(db,actor)]

@router.post('/users')
def create_user(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin':raise AppError('FORBIDDEN','仅组织管理员可创建账户',403)
    email=str(data.get('email','')).lower().strip();name=str(data.get('name','')).strip();password=data.get('password','')
    if '@' not in email or not name or not isinstance(password,str) or len(password)<8:raise AppError('VALIDATION_ERROR','请提供姓名、有效邮箱和至少8位密码')
    if db.scalar(select(User.id).where(User.email==email)):raise AppError('VALIDATION_ERROR','邮箱已存在')
    role=data.get('role','member')
    if role not in ('admin','manager','member'):raise AppError('VALIDATION_ERROR','角色无效')
    user=User(email=email,name=name,password_hash=hash_password(password),role=role,skills=data.get('skills',[]),weekly_capacity=data.get('weekly_capacity',2400),email_verified=False)
    db.add(user);db.commit();return user_public(user)

@router.patch('/users/{ident}')
def patch_user(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    user=db.get(User,ident)
    if not user:raise AppError('NOT_FOUND','用户不存在',404)
    if actor.role!='admin':
        if ident!=actor.id or set(data)-{'skills','weekly_capacity','available'}:raise AppError('FORBIDDEN','无权修改该用户',403)
    for k in ('name','role','active','skills','weekly_capacity','available','responsibilities'):
        if k in data:
            if k=='role' and data[k] not in ('admin','manager','member'):raise AppError('VALIDATION_ERROR','角色无效')
            if k=='skills' and not isinstance(data[k],list):raise AppError('VALIDATION_ERROR','技能格式无效')
            if k=='weekly_capacity' and (not isinstance(data[k],int) or not 0<=data[k]<=10080):raise AppError('VALIDATION_ERROR','周容量超出范围')
            if k=='active' and ident==actor.id and not data[k]:raise AppError('VALIDATION_ERROR','不能停用当前账户')
            setattr(user,k,data[k])
    if data.get('password'):
        if len(data['password'])<8:raise AppError('VALIDATION_ERROR','密码至少8位')
        user.password_hash=hash_password(data['password']);db.query(WebSession).filter(WebSession.user_id==ident).delete()
    db.add(AuditEvent(actor_id=actor.id,action='user.update',details={'user_id':ident,'fields':list(data)}));db.commit();return user_public(user)

@router.get('/teams')
def teams(actor=Depends(get_principal),db=Depends(get_db)):
    return [{**serialize(t),'members':[serialize(m) for m in db.scalars(select(TeamMember).where(TeamMember.team_id==t.id))]} for t in allowed_teams(db,actor)]

@router.post('/teams')
def create_team(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin':raise AppError('FORBIDDEN','仅组织管理员可创建团队',403)
    if not data.get('name'):raise AppError('VALIDATION_ERROR','团队名称不能为空')
    manager_id=data.get('manager_id',actor.id);manager=db.get(User,manager_id)
    if not manager or manager.role not in ('admin','manager'):raise AppError('VALIDATION_ERROR','请选择有效主管')
    t=Team(name=data['name'],manager_id=manager_id);db.add(t);db.flush();db.add(TeamMember(team_id=t.id,user_id=manager_id,role='manager'));db.commit();return serialize(t)

def team_manage(db,actor,ident):
    t=db.get(Team,ident)
    if not t:raise AppError('NOT_FOUND','团队不存在',404)
    tm=db.scalar(select(TeamMember).where(TeamMember.team_id==ident,TeamMember.user_id==actor.id))
    if actor.role!='admin' and not (tm and tm.role=='manager'):raise AppError('FORBIDDEN','无团队管理权限',403)
    return t

@router.patch('/teams/{ident}')
def patch_team(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    t=team_manage(db,actor,ident)
    for k in ('name','default_mail_account_id'):
        if k in data:setattr(t,k,data[k])
    db.commit();return serialize(t)

@router.post('/teams/{ident}/members')
def team_member(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    team_manage(db,actor,ident);u=db.get(User,data.get('user_id'))
    if not u or not u.active:raise AppError('VALIDATION_ERROR','用户不存在或已停用')
    role=data.get('role','member')
    if role not in ('member','manager'):raise AppError('VALIDATION_ERROR','团队角色无效')
    m=db.scalar(select(TeamMember).where(TeamMember.team_id==ident,TeamMember.user_id==u.id))
    if not m:m=TeamMember(team_id=ident,user_id=u.id);db.add(m)
    m.role=role;db.commit();return serialize(m)

@router.delete('/teams/{ident}/members/{user_id}')
def leave_team(ident:str,user_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    t=team_manage(db,actor,ident)
    if t.manager_id==user_id:raise AppError('VALIDATION_ERROR','不能移除当前团队主管')
    db.query(TeamMember).filter_by(team_id=ident,user_id=user_id).delete();db.add(AuditEvent(actor_id=actor.id,action='team.member.remove',details={'team_id':ident,'user_id':user_id}));db.commit();return {'ok':True}

@router.get('/projects')
def projects(actor=Depends(get_principal),db=Depends(get_db)):
    rows=TaskService(db,actor).get_visible_projects()
    for p in rows:
        p['members']=[serialize(m) for m in db.scalars(select(ProjectMember).where(ProjectMember.project_id==p['id']))]
        p['team_ids']=list(db.scalars(select(ProjectTeam.team_id).where(ProjectTeam.project_id==p['id'])))
    return rows

@router.post('/projects')
def create_project(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    require_manager(actor)
    if not data.get('name'):raise AppError('VALIDATION_ERROR','项目名称不能为空')
    team_ids=data.get('team_ids',[])
    for tid in team_ids:team_manage(db,actor,tid)
    p=Project(name=data['name'],description=data.get('description',''));db.add(p);db.flush();db.add(ProjectMember(project_id=p.id,user_id=actor.id,role='manager'))
    for tid in team_ids:db.add(ProjectTeam(project_id=p.id,team_id=tid))
    db.commit();return serialize(p)

def project_manage(db,actor,ident):
    p=db.get(Project,ident)
    if not p:raise AppError('NOT_FOUND','项目不存在',404)
    m=db.scalar(select(ProjectMember).where(ProjectMember.project_id==ident,ProjectMember.user_id==actor.id))
    if actor.role!='admin' and not (m and m.role=='manager'):raise AppError('FORBIDDEN','无项目管理权限',403)
    return p

@router.patch('/projects/{ident}')
def patch_project(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    p=project_manage(db,actor,ident)
    for k in ('name','description','mail_account_id'):
        if k in data:setattr(p,k,data[k])
    db.commit();return serialize(p)

@router.post('/projects/{ident}/members')
def project_member(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    project_manage(db,actor,ident);u=db.get(User,data.get('user_id'))
    if not u or not u.active:raise AppError('VALIDATION_ERROR','请选择有效用户')
    role=data.get('role','member')
    if role not in ('member','manager'):raise AppError('VALIDATION_ERROR','项目角色无效')
    m=db.scalar(select(ProjectMember).where(ProjectMember.project_id==ident,ProjectMember.user_id==u.id))
    if not m:m=ProjectMember(project_id=ident,user_id=u.id);db.add(m)
    m.role=role;db.add(AuditEvent(actor_id=actor.id,action='project.member.invite',details={'project_id':ident,'user_id':u.id}));db.commit();return serialize(m)

@router.delete('/projects/{ident}/members/{user_id}')
def remove_project_member(ident:str,user_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    project_manage(db,actor,ident)
    if user_id==actor.id:raise AppError('VALIDATION_ERROR','不能移除当前管理者')
    db.query(ProjectMember).filter_by(project_id=ident,user_id=user_id).delete();db.add(AuditEvent(actor_id=actor.id,action='project.member.remove',details={'project_id':ident,'user_id':user_id}));db.commit();return {'ok':True}

@router.post('/projects/{ident}/teams')
def project_team(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    project_manage(db,actor,ident);tid=data.get('team_id')
    if not db.get(Team,tid):raise AppError('VALIDATION_ERROR','团队不存在')
    row=db.scalar(select(ProjectTeam).where(ProjectTeam.project_id==ident,ProjectTeam.team_id==tid))
    if not row:row=ProjectTeam(project_id=ident,team_id=tid);db.add(row)
    db.add(AuditEvent(actor_id=actor.id,action='project.team.invite',details={'project_id':ident,'team_id':tid}));db.commit();return serialize(row)

@router.get('/availability')
def availability(actor=Depends(get_principal),db=Depends(get_db)):
    ids=[u.id for u in allowed_users(db,actor)];return [serialize(a) for a in db.scalars(select(Availability).where(Availability.user_id.in_(ids)))]

@router.post('/availability')
def create_availability(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    user_id=data.get('user_id',actor.id)
    if user_id!=actor.id and actor.role!='admin':raise AppError('FORBIDDEN','只能维护本人请假',403)
    if not db.get(User,user_id):raise AppError('VALIDATION_ERROR','用户不存在')
    for k in ('start_date','end_date'):
        if not data.get(k):raise AppError('VALIDATION_ERROR','缺少请假日期')
        check_date(data[k],k)
    if data['end_date']<data['start_date']:raise AppError('VALIDATION_ERROR','日期区间错误')
    a=Availability(user_id=user_id,start_date=data['start_date'],end_date=data['end_date'],reason=data.get('reason',''));db.add(a);db.commit();return serialize(a)

@router.get('/templates')
def templates(actor=Depends(get_principal),db=Depends(get_db)):return [serialize(t) for t in db.scalars(select(FieldTemplate))]

@router.post('/templates')
def create_template(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    require_manager(actor)
    if not data.get('name') or data.get('type') not in ('requirement','bug','development','document'):raise AppError('VALIDATION_ERROR','模板名称和类型必填')
    t=FieldTemplate(name=data['name'],type=data['type'],fields=data.get('fields',{}));db.add(t);db.commit();return serialize(t)

@router.patch('/templates/{ident}')
def patch_template(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    require_manager(actor);t=db.get(FieldTemplate,ident)
    if not t:raise AppError('NOT_FOUND','模板不存在',404)
    for k in ('name','fields'):
        if k in data:setattr(t,k,data[k])
    t.version+=1;db.commit();return serialize(t)

@router.get('/milestones')
def milestones(actor=Depends(get_principal),db=Depends(get_db)):
    ids=[p['id'] for p in TaskService(db,actor).get_visible_projects()];return [serialize(x) for x in db.scalars(select(Milestone).where(Milestone.project_id.in_(ids)))]

@router.post('/milestones')
def create_milestone(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    project_manage(db,actor,data.get('project_id'));check_date(data.get('due_date'),'due_date')
    if not data.get('name'):raise AppError('VALIDATION_ERROR','里程碑名称必填')
    row=Milestone(project_id=data['project_id'],name=data['name'],due_date=data.get('due_date'));db.add(row);db.commit();return serialize(row)

@router.get('/tasks')
def tasks(request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    filters=dict(request.query_params)
    if 'mine' in filters:filters['mine']=filters['mine'] in ('1','true','yes')
    return TaskService(db,actor).list_tasks(filters)

@router.post('/tasks')
def create_task(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).create_task(data)

@router.get('/tasks/{ident}')
def task_detail(ident:str,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).get_task(ident)

@router.patch('/tasks/{ident}')
def update_task(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).update_task(ident,data)

@router.get('/tasks/{ident}/events')
def events(ident:str,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).list_events(ident)

@router.get('/tasks/{ident}/plans')
def plans(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).get_task(ident);return [serialize(x) for x in db.scalars(select(PlanVersion).where(PlanVersion.task_id==ident).order_by(PlanVersion.version))]

@router.get('/tasks/{ident}/deliveries')
def deliveries(ident:str,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).list_deliveries(ident)

@router.get('/tasks/{ident}/worklogs')
def worklogs(ident:str,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).list_worklogs(ident)

@router.post('/tasks/{ident}/worklogs')
def add_worklog(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).log_work(ident,data)

@router.post('/tasks/{ident}/{action}')
def task_action(ident:str,action:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).action(ident,action,data)

@router.post('/recommendations')
def recommend(data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).recommend(data)

@router.post('/files')
async def upload_file(file:UploadFile=Upload(...),task_id:str|None=Form(None),kind:str=Form('output'),shared:bool=Form(False),sensitive:bool=Form(False),actor=Depends(get_principal),db=Depends(get_db)):
    return await save_upload(db,actor,file,task_id,kind,shared,sensitive)

@router.get('/files')
def list_files(task_id:str|None=None,actor=Depends(get_principal),db=Depends(get_db)):
    service=TaskService(db,actor);q=select(File)
    if task_id:q=q.where(File.task_id==task_id);service.get_task(task_id)
    else:q=q.where(File.created_by==actor.id)
    return [public_file(f) for f in db.scalars(q) if service.file_access(f)]

@router.get('/files/{ident}/download')
def download(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    f=db.get(File,ident)
    if not TaskService(db,actor).file_access(f):raise AppError('NOT_FOUND','附件不存在或无权访问',404)
    path=DATA_DIR/'files'/f.storage_key
    if not path.is_file():raise AppError('NOT_FOUND','文件暂不可用',404)
    db.add(AuditEvent(actor_id=actor.id,action='file.download',details={'file_id':ident}));db.commit()
    return FileResponse(path,filename=f.filename,media_type=f.content_type,headers={'X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})

@router.get('/files/{ident}/text')
def file_text(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    f=db.get(File,ident)
    if not TaskService(db,actor).file_access(f):raise AppError('NOT_FOUND','附件不存在或无权访问',404)
    return {'text':f.text,'evidence':f.evidence,'parse_status':f.parse_status}

@router.patch('/files/{ident}')
def patch_file(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    f=db.get(File,ident);service=TaskService(db,actor)
    if not f or (f.task_id and not service.manages(db.get(Task,f.task_id))) or (not f.task_id and f.created_by!=actor.id):raise AppError('NOT_FOUND','附件不存在或无权访问',404)
    for key in ('shared','sensitive'):
        if key in data:setattr(f,key,bool(data[key]))
    db.add(AuditEvent(actor_id=actor.id,action='file.permissions',details={'file_id':ident}));db.commit();return public_file(f)
