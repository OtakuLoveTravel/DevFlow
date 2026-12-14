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
from task_center.services import TYPES,TaskService,serialize,check_date,invalidate_task_leases
from task_center.files import save_upload,public_file
from task_center import identity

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
    visible_projects=select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id)
    project_teams=select(ProjectTeam.team_id).where(ProjectTeam.project_id.in_(visible_projects))
    return list(db.scalars(select(Team).where(or_(Team.id.in_(ids),Team.id.in_(project_teams)))))

@router.post('/auth/login')
def login(data:dict,response:Response,request:Request,db=Depends(get_db)):
    identifier=data.get('identifier',data.get('email',''));password=data.get('password','')
    if not isinstance(identifier,str) or not identifier.strip():raise AppError('INVALID_CREDENTIALS','账号或密码错误',401)
    identifier=identifier.strip()
    user=db.scalar(select(User).where(or_(User.username==identifier, (User.email==identifier.lower()) & or_(User.email_verified==True,User.username.is_(None)))))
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

@router.post('/auth/password/change')
def change_password(data:dict,request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    token=request.cookies.get('tc_session','')
    user=identity.change_password(db,db.get(User,actor.id),data.get('current_password'),data.get('new_password'),hashlib.sha256(token.encode()).hexdigest())
    return user_public(user)

@router.post('/auth/email/bind/request')
def request_email_binding(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return identity.request_binding(db,actor,data.get('email'))

@router.post('/auth/email/bind/confirm')
def confirm_email_binding(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return identity.confirm_binding(db,actor,data.get('token'))

@router.post('/auth/email-verification/request')
def request_email_verification(actor=Depends(get_principal),db=Depends(get_db)):
    user=db.get(User,actor.id)
    if user.email_verified:return {'verified':True}
    if not user.email:raise AppError('VALIDATION_ERROR','请先申请绑定本人邮箱')
    return identity.request_binding(db,actor,user.email)

@router.post('/auth/email-verification/confirm')
def confirm_email_verification(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return identity.confirm_binding(db,actor,data.get('token'),legacy=True)

@router.post('/users/{ident}/initial-email')
def initial_email(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return user_public(identity.assign_initial_email(db,actor,ident,data.get('email')))

@router.post('/users/{ident}/reset-password')
def reset_password(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin' or actor.agent_id:raise AppError('FORBIDDEN','仅组织管理员可重置密码',403)
    user=db.get(User,ident)
    if not user:raise AppError('NOT_FOUND','用户不存在',404)
    temp_password=identity.initial_password()
    user.password_hash=hash_password(temp_password);user.must_change_password=True
    identity.revoke_credentials(db,ident)
    db.add(AuditEvent(actor_id=actor.id,action='user.password.reset',details={'user_id':ident}));db.commit()
    return {'temp_password':temp_password,'user':user_public(user)}

@router.get('/bootstrap')
def bootstrap(actor=Depends(get_principal),db=Depends(get_db)):
    service=TaskService(db,actor);projects=service.get_visible_projects();ids=[p['id'] for p in projects]
    for p in projects:
        p['members']=[serialize(m) for m in db.scalars(select(ProjectMember).where(ProjectMember.project_id==p['id']))]
        p['team_ids']=list(db.scalars(select(ProjectTeam.team_id).where(ProjectTeam.project_id==p['id'])))
        p['customer_links']=[serialize(link) for link in db.scalars(select(ProjectCustomer).where(ProjectCustomer.project_id==p['id']))]
    teams=[{**serialize(t),'members':[serialize(m) for m in db.scalars(select(TeamMember).where(TeamMember.team_id==t.id))]} for t in allowed_teams(db,actor)]
    links=list(db.scalars(select(ProjectCustomer).where(ProjectCustomer.project_id.in_(ids))))
    customer_query=select(Customer) if actor.role=='admin' and not actor.agent_id else select(Customer).where(Customer.id.in_([link.customer_id for link in links]))
    return {'customers':[serialize(c) for c in db.scalars(customer_query)],'project_customers':[serialize(link) for link in links],'user':{**user_public(db.get(User,actor.id)),'managed_project_ids':ids if actor.role=='admin' else list(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id,ProjectMember.role=='manager'))),'managed_team_ids':[t['id'] for t in teams] if actor.role=='admin' else list(db.scalars(select(TeamMember.team_id).where(TeamMember.user_id==actor.id,TeamMember.role=='manager')))},'teams':teams,'projects':projects,'users':[user_public(u) for u in allowed_users(db,actor)],'templates':[serialize(t) for t in db.scalars(select(FieldTemplate))],'milestones':[serialize(x) for x in db.scalars(select(Milestone).where(Milestone.project_id.in_(ids)))]}

@router.get('/users')
def users(actor=Depends(get_principal),db=Depends(get_db)):return [user_public(u) for u in allowed_users(db,actor)]

@router.post('/users')
def create_user(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin':raise AppError('FORBIDDEN','仅组织管理员可创建账户',403)
    name=str(data.get('name','')).strip();email=identity.normalize_email(data.get('email'),optional=True);username=identity.normalize_username(data.get('username') or name);initial='password' not in data or data['password'] is None or data['password']=='';password=identity.initial_password() if initial else data['password']
    if not (username or email) or not name or not isinstance(password,str) or not (len(password)<=1024 and (initial or len(password)>=8)):raise AppError('VALIDATION_ERROR','请提供姓名、账号或邮箱和至少8位密码')
    identity.identity_available(db,username=username,email=email)
    role=data.get('role','member')
    if role not in ('admin','manager','member'):raise AppError('VALIDATION_ERROR','角色无效')
    if not isinstance(data.get('skills',[]),list) or not all(isinstance(s,str) for s in data.get('skills',[])):raise AppError('VALIDATION_ERROR','技能必须为字符串列表')
    capacity=data.get('weekly_capacity',2400)
    if not isinstance(capacity,int) or isinstance(capacity,bool) or not 0<=capacity<=10080:raise AppError('VALIDATION_ERROR','周容量超出范围')
    user=User(email=email,username=username,must_change_password=True if initial else bool(data.get('must_change_password',bool(username))),name=name,password_hash=hash_password(password),role=role,skills=data.get('skills',[]),weekly_capacity=capacity,email_verified=False,responsibilities=str(data.get('responsibilities',''))[:10000],available=bool(data.get('available',True)))
    db.add(user);identity.commit_identity(db);return user_public(user)

@router.patch('/users/{ident}')
def patch_user(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    data=dict(data)
    TaskService(db,actor).write_lock()
    user=db.get(User,ident)
    if not user:raise AppError('NOT_FOUND','用户不存在',404)
    if actor.role!='admin':
        profile={'skills','weekly_capacity','available','responsibilities'}
        managed_projects=select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id,ProjectMember.role=='manager')
        managed_teams=select(TeamMember.team_id).where(TeamMember.user_id==actor.id,TeamMember.role=='manager')
        target_in_project=db.scalar(select(ProjectMember.id).where(ProjectMember.user_id==ident,ProjectMember.project_id.in_(managed_projects)))
        target_in_team=db.scalar(select(TeamMember.id).where(TeamMember.user_id==ident,TeamMember.team_id.in_(managed_teams)))
        if (ident!=actor.id and not (target_in_project or target_in_team)) or set(data)-profile:raise AppError('FORBIDDEN','仅可维护获授权成员的职责、技能、容量和可用性',403)
    if 'email' in data:
        incoming_email=identity.normalize_email(data['email'],optional=True)
        if incoming_email!=identity.normalize_email(user.email,optional=True):raise AppError('VALIDATION_ERROR','邮箱须由本人通过验证码绑定')
        data.pop('email')
    if 'role' in data and data['role'] not in ('admin','manager','member'):raise AppError('VALIDATION_ERROR','角色无效')
    if 'active' in data and not isinstance(data['active'],bool):raise AppError('VALIDATION_ERROR','账号启用状态须为布尔值')
    if user.role=='admin' and user.active and (data.get('role',user.role)!='admin' or data.get('active') is False):
        another_admin=db.scalar(select(User.id).where(User.role=='admin',User.active.is_(True),User.id!=ident))
        if not another_admin:raise AppError('VALIDATION_ERROR','不能降级或停用最后一位有效组织管理员')
    if data.get('active') is False:
        for project_id in db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id==ident,ProjectMember.role=='manager')):protect_last_project_manager(db,project_id,ident)
        identity.revoke_credentials(db,ident)
    if 'username' in data:
        username=identity.normalize_username(data['username'])
        if not username and not user.email:raise AppError('VALIDATION_ERROR','账号与邮箱不能同时为空')
        identity.identity_available(db,username=username,exclude=ident);user.username=username
    for k in ('name','role','active','skills','weekly_capacity','available','responsibilities'):
        if k in data:
            if k=='role' and data[k] not in ('admin','manager','member'):raise AppError('VALIDATION_ERROR','角色无效')
            if k=='skills' and (not isinstance(data[k],list) or any(not isinstance(s,str) for s in data[k])):raise AppError('VALIDATION_ERROR','技能须为字符串数组')
            if k=='weekly_capacity' and (not isinstance(data[k],int) or not 0<=data[k]<=10080):raise AppError('VALIDATION_ERROR','周容量超出范围')
            if k=='active' and ident==actor.id and not data[k]:raise AppError('VALIDATION_ERROR','不能停用当前账户')
            setattr(user,k,data[k])
    if data.get('password'):
        if not isinstance(data['password'],str) or not 8<=len(data['password'])<=1024:raise AppError('VALIDATION_ERROR','密码至少8位')
        user.password_hash=hash_password(data['password']);user.must_change_password=True;identity.revoke_credentials(db,ident)
    db.add(AuditEvent(actor_id=actor.id,action='user.update',details={'user_id':ident,'fields':list(data)}));identity.commit_identity(db);return user_public(user)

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
        p['customer_links']=[serialize(link) for link in db.scalars(select(ProjectCustomer).where(ProjectCustomer.project_id==p['id']))]
    return rows

@router.post('/projects')
def create_project(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    from task_center.workspace import require_management_access
    require_management_access(db,actor)
    if not data.get('name'):raise AppError('VALIDATION_ERROR','项目名称不能为空')
    team_ids=data.get('team_ids',[])
    for tid in team_ids:team_manage(db,actor,tid)
    from task_center.workspace import validate_git_url
    git_url=validate_git_url(data.get('git_url',''))
    p=Project(name=data['name'],description=data.get('description',''),git_url=git_url);db.add(p);db.flush();db.add(ProjectMember(project_id=p.id,user_id=actor.id,role='manager'))
    for tid in team_ids:db.add(ProjectTeam(project_id=p.id,team_id=tid))
    set_project_managers(db,actor,p.id,data.get('manager_ids',[actor.id]));db.commit();return project_public(db,p)

@router.get('/projects/{ident}/progress')
def project_progress(ident:str,actor=Depends(get_principal),db=Depends(get_db),customer_id:str|None=None):
    svc=TaskService(db,actor)
    if not svc.project_access(ident):raise AppError('NOT_FOUND','项目不存在或未授权',404)
    query=select(Task).join(Project,Project.id==Task.project_id).where(Task.project_id==ident,Task.status.not_in(['draft','cancelled','paused']),Project.status!='paused')
    if customer_id:query=query.where(Task.customer_id==customer_id)
    rows=list(db.scalars(query))
    names=dict(db.execute(select(User.id,User.name)).all())
    fields=('id','number','title','type','status','progress','project_id','owner_team_id','assignee_id','start_date','due_date','created_at','milestone_id','customer_id','accepted_at','completed_at')
    items=[{**{k:getattr(t,k) for k in fields},'can_open':svc.can_access(t),'assignee_name':names.get(t.assignee_id,'未分配')} for t in rows]
    accepted=sum(t.status=='accepted' for t in rows)
    return {'project_id':ident,'tasks':items,'totals':{'effective':len(rows),'accepted':accepted,'progress':round(accepted/len(rows)*100,1) if rows else 0,'planned_minutes':sum(t.estimated_minutes for t in rows)}}

def project_manage(db,actor,ident):
    p=db.get(Project,ident)
    if not p:raise AppError('NOT_FOUND','项目不存在',404)
    m=db.scalar(select(ProjectMember).where(ProjectMember.project_id==ident,ProjectMember.user_id==actor.id))
    if actor.role!='admin' and not (m and m.role=='manager'):raise AppError('FORBIDDEN','无项目管理权限',403)
    return p

def project_public(db,project):
    return {**serialize(project),'manager_ids':list(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id==project.id,ProjectMember.role=='manager')))}


def set_project_managers(db,actor,project_id,manager_ids):
    if not isinstance(manager_ids,list) or not manager_ids or len(manager_ids)>100 or any(not isinstance(i,str) for i in manager_ids):raise AppError('VALIDATION_ERROR','项目至少需要一位负责人，最多100位')
    users=[db.get(User,i) for i in set(manager_ids)]
    if any(not u or not u.active for u in users):raise AppError('VALIDATION_ERROR','请选择有效项目负责人')
    rows=list(db.scalars(select(ProjectMember).where(ProjectMember.project_id==project_id)))
    current={m.user_id:m for m in rows}
    for m in rows:m.role='manager' if m.user_id in manager_ids else 'member'
    for u in users:
        if u.id not in current:db.add(ProjectMember(project_id=project_id,user_id=u.id,role='manager'))
    db.add(AuditEvent(actor_id=actor.id,action='project.managers.configure',details={'project_id':project_id,'manager_ids':sorted(set(manager_ids))}))


def protect_last_project_manager(db,project_id,user_id,new_role=None):
    existing=db.scalar(select(ProjectMember).where(ProjectMember.project_id==project_id,ProjectMember.user_id==user_id))
    if existing and existing.role=='manager' and new_role!='manager':
        other=db.scalar(select(ProjectMember.id).join(User,User.id==ProjectMember.user_id).where(ProjectMember.project_id==project_id,ProjectMember.user_id!=user_id,ProjectMember.role=='manager',User.active.is_(True)))
        if not other:raise AppError('VALIDATION_ERROR','不能移除项目最后一位负责人')


@router.patch('/projects/{ident}')
def patch_project(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    p=project_manage(db,actor,ident)
    old_repository=p.git_url or ''
    if 'status' in data:
        if data['status'] not in ('active','paused'):raise AppError('VALIDATION_ERROR','项目状态无效')
        p.status=data['status']
        db.add(AuditEvent(actor_id=actor.id,action='project.status',details={'project_id':ident,'status':p.status}))
    if 'manager_ids' in data:set_project_managers(db,actor,ident,data['manager_ids'])
    if 'git_url' in data:
        from task_center.workspace import validate_git_url
        p.git_url=validate_git_url(data['git_url'])
    if data.get('status')=='paused' or old_repository!=(p.git_url or ''):
        invalidate_task_leases(db, select(Task.id).where(Task.project_id==ident))
    for k in ('name','description','mail_account_id'):
        if k in data:setattr(p,k,data[k])
    db.commit();return project_public(db,p)

@router.post('/projects/{ident}/members')
def project_member(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    project_manage(db,actor,ident);u=db.get(User,data.get('user_id'))
    if not u or not u.active:raise AppError('VALIDATION_ERROR','请选择有效用户')
    role=data.get('role','member')
    if role not in ('member','manager'):raise AppError('VALIDATION_ERROR','项目角色无效')
    protect_last_project_manager(db,ident,u.id,role)
    m=db.scalar(select(ProjectMember).where(ProjectMember.project_id==ident,ProjectMember.user_id==u.id))
    if not m:m=ProjectMember(project_id=ident,user_id=u.id);db.add(m)
    m.role=role;db.add(AuditEvent(actor_id=actor.id,action='project.member.invite',details={'project_id':ident,'user_id':u.id}));db.commit();return serialize(m)

@router.delete('/projects/{ident}/members/{user_id}')
def remove_project_member(ident:str,user_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    TaskService(db,actor).write_lock()
    project_manage(db,actor,ident)
    protect_last_project_manager(db,ident,user_id)
    if user_id==actor.id:raise AppError('VALIDATION_ERROR','不能移除当前管理者')
    from task_center.entrypoints.mcp.models import TaskLease
    for lease in db.scalars(select(TaskLease).join(Task,Task.id==TaskLease.task_id).where(Task.project_id==ident,TaskLease.assignee_id==user_id)):lease.active=False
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
    if user_id!=actor.id and actor.role!='admin':
        managed_projects=select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id,ProjectMember.role=='manager')
        managed_teams=select(TeamMember.team_id).where(TeamMember.user_id==actor.id,TeamMember.role=='manager')
        authorized=db.scalar(select(ProjectMember.id).where(ProjectMember.user_id==user_id,ProjectMember.project_id.in_(managed_projects))) or db.scalar(select(TeamMember.id).where(TeamMember.user_id==user_id,TeamMember.team_id.in_(managed_teams)))
        if not authorized:raise AppError('FORBIDDEN','无权维护该成员请假',403)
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
    if not data.get('name') or data.get('type') not in TYPES:raise AppError('VALIDATION_ERROR','模板名称和类型必填')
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

@router.get('/tasks/recycled-drafts')
def recycled_drafts(request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    filters=dict(request.query_params);filters['_discarded_only']=True
    return TaskService(db,actor).list_tasks(filters)

@router.post('/tasks/batch-drafts')
def batch_drafts(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).batch_drafts(data)

@router.post('/tasks/batch-publish')
def batch_publish_tasks(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).batch_publish_drafts(data)

@router.get('/tasks/{ident}')
def task_detail(ident:str,actor=Depends(get_principal),db=Depends(get_db)):
    service = TaskService(db, actor)
    task = service.get_task(ident)
    task['related_tasks'] = service.related_tasks(ident)
    return task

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
    service=TaskService(db,actor)
    if task_id:service.get_task(task_id);rows=service.task_files(task_id)
    else:rows=list(db.scalars(select(File).where(File.created_by==actor.id)))
    result=[]
    for f in rows:
        if service.file_access(f):
            item=public_file(f)
            link=db.scalar(select(TaskFile).where(TaskFile.task_id==task_id,TaskFile.file_id==f.id)) if task_id else None
            if link:item['shared']=link.shared;item['task_id']=task_id
            result.append(item)
    return result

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
    service=TaskService(db,actor)
    service.write_lock()
    f=db.get(File,ident)
    linked_task=data.get('task_id')
    link=db.scalar(select(TaskFile).where(TaskFile.task_id==linked_task,TaskFile.file_id==ident)) if linked_task else None
    def update_permissions(target):
        before=(target.shared,f.sensitive)
        if 'shared' in data:target.shared=bool(data['shared'])
        if 'sensitive' in data:f.sensitive=bool(data['sensitive'])
        if f.kind!='output' and before!=(target.shared,f.sensitive):
            # 同一材料可能经多个任务授权，撤销共享后不能沿用旧执行上下文。
            attached=select(TaskFile.task_id).where(TaskFile.file_id==ident)
            invalidate_task_leases(db,select(Task.id).where(or_(Task.id==f.task_id,Task.id.in_(attached))))
    if link:
        task=service._load(linked_task)
        if not service.manages(task):raise AppError('FORBIDDEN','无附件授权权限',403)
        update_permissions(link)
        db.add(AuditEvent(actor_id=actor.id,action='file.permissions',details={'file_id':ident,'task_id':linked_task}));db.commit();return dict(public_file(f),shared=link.shared,task_id=linked_task)
    if not f or (f.task_id and not service.manages(db.get(Task,f.task_id))) or (not f.task_id and f.created_by!=actor.id):raise AppError('NOT_FOUND','附件不存在或无权访问',404)
    update_permissions(f)
    db.add(AuditEvent(actor_id=actor.id,action='file.permissions',details={'file_id':ident}));db.commit();return public_file(f)
