import hashlib
import secrets
import os
from datetime import datetime,timedelta,timezone
from fastapi import APIRouter,Depends,Request,Response,UploadFile,File as Upload,Form
from fastapi.responses import FileResponse
from sqlalchemy import select,or_,func
from task_center.core.database import get_db,DATA_DIR
from task_center.core.security import session_cookie,get_principal,principal_for_user,hash_password,verify_password,require_manager,reads_organization
from task_center.core.errors import AppError
from task_center.opc.visibility import team_scope_version
from task_center.opc.service import entry_flags
from task_center.models import *
from task_center.services import TYPES,TaskService,serialize,check_date,invalidate_task_leases
from task_center.files import save_upload,public_file
from task_center import identity, organization, leave, personal_work, dependency_replacement, review_rounds

router=APIRouter(prefix='/api/v1')

def user_public(user, *, include_gender=False):
    data = serialize(user)
    for key in ('password_hash', 'locale'):
        data.pop(key, None)
    if not include_gender:
        data.pop('gender', None)
    return data


def account_gender(value: object) -> str | None:
    if value not in (None, 'male', 'female'):
        raise AppError('INVALID_GENDER', '性别无效', 422)
    return value

def allowed_users(db,actor,visible_project_ids=None):
    if reads_organization(actor):return list(db.scalars(select(User)))
    projects = visible_project_ids if visible_project_ids is not None else [p['id'] for p in TaskService(db,actor).get_visible_projects()]
    ids=select(ProjectMember.user_id).where(ProjectMember.project_id.in_(projects))
    return list(db.scalars(select(User).where(or_(User.id==actor.id,User.id.in_(ids)))))

def allowed_teams(db,actor):
    if reads_organization(actor):return list(db.scalars(select(Team)))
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
    response.set_cookie(session_cookie(),token,httponly=True,secure=request.url.scheme=='https',samesite='lax',max_age=43200,path='/')
    return {'user':user_public(user),'csrf_token':csrf}

@router.get('/auth/me')
def me(request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.delegated_by:
        user = db.get(User,actor.id)
        return {**user_public(user, include_gender=True), 'locale':user.locale}
    token=request.cookies.get(session_cookie(),'');session=db.scalar(select(WebSession).where(WebSession.token_hash==hashlib.sha256(token.encode()).hexdigest()))
    user = db.get(User, actor.id)
    return {**user_public(user, include_gender=True), **entry_flags(db, actor),
            'locale': user.locale, 'csrf_token': session.csrf}


@router.post('/auth/gender')
def save_gender(data: dict, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    if set(data) != {'gender'}:
        raise AppError('INVALID_GENDER', '性别无效', 422)
    gender = account_gender(data['gender'])
    db.get(User, actor.id).gender = gender
    db.commit()
    return {'gender': gender}


@router.post('/auth/locale')
def save_locale(data: dict, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    if set(data) != {'locale'} or data['locale'] not in ('zh-CN', 'en-US'):
        raise AppError('INVALID_LOCALE', '不支持的语言', 422)
    user = db.get(User, actor.id)
    user.locale = data['locale']
    db.commit()
    return {'locale': user.locale}


@router.post('/auth/logout')
def logout(request:Request,response:Response,actor=Depends(get_principal),db=Depends(get_db)):
    token=request.cookies.get(session_cookie(),'');db.query(WebSession).filter(WebSession.token_hash==hashlib.sha256(token.encode()).hexdigest()).delete();db.commit();response.delete_cookie(session_cookie(),path='/');return {'ok':True}

@router.post('/auth/password/change')
def change_password(data:dict,request:Request,actor=Depends(get_principal),db=Depends(get_db)):
    token=request.cookies.get(session_cookie(),'')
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

def teams_with_members(db, actor):
    rows = {team.id: dict(serialize(team), members=[]) for team in allowed_teams(db, actor)}
    if rows:
        for member in db.scalars(select(TeamMember).where(TeamMember.team_id.in_(list(rows)))):
            rows[member.team_id]['members'].append(serialize(member))
    return list(rows.values())


def recent_task_choices(db, actor, project_ids, customer_ids):
    """Only the caller's own choices, newest first. Never include imported rows."""
    query = select(Task.id, Task.project_id, Task.customer_id).where(
        Task.created_by == actor.id, Task.project_id.in_(project_ids),
        Task.source_batch_id.is_(None), Task.source_row.is_(None),
        func.json_extract(Task.fields, '$._discarded_task').is_(None),
        func.json_extract(Task.fields, '$._discarded_draft').is_(None),
    ).order_by(Task.created_at.desc(), Task.id.desc()).limit(100)
    return [dict(id=tid, project_id=pid, customer_id=cid if cid in customer_ids else None)
            for tid, pid, cid in db.execute(query)]


@router.get('/bootstrap')
def bootstrap(actor=Depends(get_principal),db=Depends(get_db)):
    projects = TaskService(db,actor).get_visible_projects(with_relations=True)
    ids = [p['id'] for p in projects]
    teams = teams_with_members(db, actor)
    links = [link for project in projects for link in project['customer_links']]
    customer_query = select(Customer)
    if not reads_organization(actor):
        customer_query = customer_query.where(Customer.id.in_([link['customer_id'] for link in links]))
    people = allowed_users(db, actor, ids)
    account = next(person for person in people if person.id == actor.id)
    user = {**user_public(account, include_gender=True), 'locale': account.locale}
    user['team_scope_version'] = team_scope_version(actor, projects, teams)
    user.update(entry_flags(db, actor))
    user['managed_project_ids'] = [p['id'] for p in projects
                                   if actor.role == 'admin' or (actor.role != 'viewer' and actor.id in p['manager_ids'])]
    user['managed_team_ids'] = [t['id'] for t in teams if actor.role == 'admin' or (actor.role != 'viewer' and any(
        m['user_id'] == actor.id and m['role'] == 'manager' for m in t['members']))]
    customers = [serialize(c) for c in db.scalars(customer_query)]
    return {
        'customers': customers,
        'recent_task_choices': recent_task_choices(db, actor, ids, {c['id'] for c in customers}),
        'project_customers': links, 'user': user, 'teams': teams, 'projects': projects,
        'users': [user_public(u, include_gender=actor.role == 'admin' or u.id == actor.id) for u in people],
        'templates': [serialize(t) for t in db.scalars(select(FieldTemplate))],
        'leave_periods': leave.periods(db, actor, compact=True),
        'milestones': [serialize(x) for x in db.scalars(select(Milestone).where(Milestone.project_id.in_(ids)))],
    }


@router.get('/users')
def users(actor=Depends(get_principal),db=Depends(get_db)):return [user_public(u, include_gender=actor.role == 'admin' or u.id == actor.id) for u in allowed_users(db,actor)]

@router.post('/users')
def create_user(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    if actor.role!='admin':raise AppError('FORBIDDEN','仅组织管理员可创建账户',403)
    name=str(data.get('name','')).strip();email=identity.normalize_email(data.get('email'),optional=True);username=identity.normalize_username(data.get('username') or name);initial='password' not in data or data['password'] is None or data['password']=='';password=identity.initial_password() if initial else data['password']
    if not (username or email) or not name or not isinstance(password,str) or not (len(password)<=1024 and (initial or len(password)>=8)):raise AppError('VALIDATION_ERROR','请提供姓名、账号或邮箱和至少8位密码')
    identity.identity_available(db,username=username,email=email)
    role=data.get('role','member')
    if role not in ('admin','manager','member','viewer'):raise AppError('VALIDATION_ERROR','角色无效')
    if not isinstance(data.get('skills',[]),list) or not all(isinstance(s,str) for s in data.get('skills',[])):raise AppError('VALIDATION_ERROR','技能必须为字符串列表')
    if not isinstance(data.get('active',True),bool):raise AppError('VALIDATION_ERROR','账号启用状态须为布尔值')
    user=User(gender=account_gender(data.get('gender')),email=email,username=username,active=data.get('active',True),must_change_password=True if initial else bool(data.get('must_change_password',bool(username))),name=name,password_hash=hash_password(password),role=role,skills=data.get('skills',[]),email_verified=False,responsibilities=str(data.get('responsibilities',''))[:10000],available=bool(data.get('available',True)))
    db.add(user);identity.commit_identity(db);return user_public(user, include_gender=actor.role == 'admin' or user.id == actor.id)

@router.patch('/users/{ident}')
def patch_user(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    data=dict(data)
    TaskService(db,actor).write_lock()
    user=db.get(User,ident)
    if not user:raise AppError('NOT_FOUND','用户不存在',404)
    if actor.role!='admin':
        profile={'skills','available','responsibilities'}
        managed_projects=select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id,ProjectMember.role=='manager')
        managed_teams=select(TeamMember.team_id).where(TeamMember.user_id==actor.id,TeamMember.role=='manager')
        target_in_project=db.scalar(select(ProjectMember.id).where(ProjectMember.user_id==ident,ProjectMember.project_id.in_(managed_projects)))
        target_in_team=db.scalar(select(TeamMember.id).where(TeamMember.user_id==ident,TeamMember.team_id.in_(managed_teams)))
        if (ident!=actor.id and not (target_in_project or target_in_team)) or set(data)-profile:raise AppError('FORBIDDEN','仅可维护获授权成员的职责、技能和可用性',403)
    if 'gender' in data:
        user.gender = account_gender(data['gender'])
    if 'email' in data:
        incoming_email=identity.normalize_email(data['email'],optional=True)
        if incoming_email!=identity.normalize_email(user.email,optional=True):raise AppError('VALIDATION_ERROR','邮箱须由本人通过验证码绑定')
        data.pop('email')
    if 'role' in data and data['role'] not in ('admin','manager','member','viewer'):raise AppError('VALIDATION_ERROR','角色无效')
    if 'active' in data and not isinstance(data['active'],bool):raise AppError('VALIDATION_ERROR','账号启用状态须为布尔值')
    if user.role=='admin' and user.active and (data.get('role',user.role)!='admin' or data.get('active') is False):
        another_admin=db.scalar(select(User.id).where(User.role=='admin',User.active.is_(True),User.id!=ident))
        if not another_admin:raise AppError('VALIDATION_ERROR','不能降级或停用最后一位有效组织管理员')
    if data.get('active') is False:
        # 停用只关闭登录。保留项目/团队关系、执行分工、邮件设置与可用性。
        db.query(WebSession).filter(WebSession.user_id==ident).delete(synchronize_session=False)
    watched = review_rounds.for_member(db,ident) if data.get('role',user.role) != user.role else set()
    if 'role' in data and 'viewer' in (data['role'], user.role):
        # 旧库中降权遗留的派单也不能在恢复角色时复活。
        from task_center.devices import cancel_viewer_requests
        cancel_viewer_requests(db, actor, ident)
    if data.get('role') == 'viewer' and user.role != 'viewer':
        from task_center.assignment_review import capture_pending
        from task_center.handoff import capture_assignment_stop
        capture_pending(db, actor, ident)
        capture_assignment_stop(db, actor, user_id=ident)
        # 旧的写凭证及任务租约不能随角色切换继续执行。
        identity.revoke_credentials(db, ident)
    if 'username' in data:
        username=identity.normalize_username(data['username'])
        if not username and not user.email:raise AppError('VALIDATION_ERROR','账号与邮箱不能同时为空')
        identity.identity_available(db,username=username,exclude=ident);user.username=username
    for k in ('name','role','active','skills','available','responsibilities'):
        if k in data:
            if k=='role' and data[k] not in ('admin','manager','member','viewer'):raise AppError('VALIDATION_ERROR','角色无效')
            if k=='skills' and (not isinstance(data[k],list) or any(not isinstance(s,str) for s in data[k])):raise AppError('VALIDATION_ERROR','技能须为字符串数组')
            if k=='active' and ident==actor.id and not data[k]:raise AppError('VALIDATION_ERROR','不能停用当前账户')
            setattr(user,k,data[k])
    if data.get('password'):
        if not isinstance(data['password'],str) or not 8<=len(data['password'])<=1024:raise AppError('VALIDATION_ERROR','密码至少8位')
        user.password_hash=hash_password(data['password']);user.must_change_password=True;identity.revoke_credentials(db,ident)
    review_rounds.refresh(db,watched)
    db.add(AuditEvent(actor_id=actor.id,action='user.update',details={'user_id':ident,'fields':list(data)}));identity.commit_identity(db);return user_public(user, include_gender=actor.role == 'admin' or user.id == actor.id)

@router.get('/organization/mail-senders')
def organization_mail_senders(actor=Depends(get_principal),db=Depends(get_db)):
    return organization.mail_senders(db, actor)

@router.get('/teams')
def teams(actor=Depends(get_principal),db=Depends(get_db)):
    return teams_with_members(db, actor)

@router.post('/teams')
def create_team(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    team=organization.new_team(db,actor,data)
    db.commit()
    return serialize(team)

def team_manage(db,actor,ident):
    return organization.managed_target(db, actor, Team, ident)

@router.patch('/teams/{ident}')
def patch_team(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    t=team_manage(db,actor,ident)
    if 'default_mail_account_id' in data:
        organization.set_sender(db, actor, t, data['default_mail_account_id'], keep_existing=True)
    if 'name' in data:t.name=data['name']
    db.commit();return serialize(t)

@router.put('/teams/{ident}/members')
def replace_team_members(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    result=organization.replace_members(db, actor, team_manage(db,actor,ident), data)
    db.commit();return result

@router.post('/teams/{ident}/members')
def team_member(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    member=organization.upsert_member(db, actor, team_manage(db,actor,ident), data)
    db.commit();return serialize(member)

@router.delete('/teams/{ident}/members/{user_id}')
def leave_team(ident:str,user_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    organization.remove_member(db, actor, team_manage(db,actor,ident), user_id)
    db.commit();return {'ok':True}

@router.get('/projects')
def projects(actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).get_visible_projects(with_relations=True)

@router.post('/projects')
def create_project(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    project=organization.new_project(db,actor,data)
    db.commit()
    return project_public(db,project)

@router.post('/projects/first')
def create_first_project(data:organization.FirstProject,actor=Depends(get_principal),db=Depends(get_db)):
    return project_public(db,organization.first_project(db,actor,data))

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
    return {'project_id':ident,'tasks':items,'totals':{'effective':len(rows),'accepted':accepted,'progress':round(accepted/len(rows)*100,1) if rows else 0}}

def project_manage(db,actor,ident):
    return organization.managed_target(db, actor, Project, ident)

def project_public(db,project):
    return {**serialize(project),'manager_ids':list(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id==project.id,ProjectMember.role=='manager')))}


@router.patch('/projects/{ident}')
def patch_project(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    p=project_manage(db,actor,ident)
    old_repository=p.git_url or ''
    watched = review_rounds.watch(db, Task.project_id == ident) if 'manager_ids' in data or 'status' in data else set()
    if 'status' in data:
        if data['status'] not in ('active','paused'):raise AppError('VALIDATION_ERROR','项目状态无效')
        p.status=data['status']
        db.add(AuditEvent(actor_id=actor.id,action='project.status',details={'project_id':ident,'status':p.status}))
    if 'manager_ids' in data:organization.set_project_managers(db,actor,p,data['manager_ids'])
    if 'mail_account_id' in data:
        organization.set_sender(db, actor, p, data['mail_account_id'], keep_existing=True)
    if 'git_url' in data:
        from task_center.workspace import validate_git_url
        p.git_url=validate_git_url(data['git_url'])
    if data.get('status')=='paused' or old_repository!=(p.git_url or ''):
        invalidate_task_leases(db, select(Task.id).where(Task.project_id==ident))
    for k in ('name','description'):
        if k in data:setattr(p,k,data[k])
    review_rounds.refresh(db,watched)
    db.commit();return project_public(db,p)

@router.put('/projects/{ident}/members')
def replace_project_members(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    project = project_manage(db,actor,ident)
    watched = review_rounds.watch(db, Task.project_id == ident)
    result=organization.replace_members(db, actor, project, data)
    review_rounds.refresh(db,watched)
    db.commit();return result

@router.post('/projects/{ident}/members')
def project_member(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    project = project_manage(db,actor,ident)
    watched = review_rounds.watch(db, Task.project_id == ident)
    member=organization.upsert_member(db, actor, project, data)
    review_rounds.refresh(db,watched)
    db.commit();return serialize(member)

@router.delete('/projects/{ident}/members/{user_id}')
def remove_project_member(ident:str,user_id:str,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    project = project_manage(db,actor,ident)
    watched = review_rounds.watch(db, Task.project_id == ident)
    organization.remove_member(db, actor, project, user_id)
    review_rounds.refresh(db,watched)
    db.commit();return {'ok':True}

@router.post('/projects/{ident}/teams')
def project_team(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    organization.begin_write(db, actor)
    project=project_manage(db,actor,ident)
    tid=data.get('team_id')
    if not isinstance(tid,str) or not any(team.id==tid for team in allowed_teams(db,actor)):
        raise AppError('VALIDATION_ERROR','团队不存在或不可见')
    row=db.scalar(select(ProjectTeam).where(ProjectTeam.project_id==ident,ProjectTeam.team_id==tid))
    if not row:
        if project.mail_account_id:
            team_ids=organization.project_teams(db, ident)
            organization.check_sender(db, actor, project.mail_account_id, [*team_ids, tid])
        row=ProjectTeam(project_id=ident,team_id=tid)
        db.add(row)
        db.add(AuditEvent(actor_id=actor.id,action='project.team.invite',details={'project_id':ident,'team_id':tid}))
    db.commit();return serialize(row)

@router.get('/availability')
def availability(actor=Depends(get_principal), db=Depends(get_db)):
    return leave.periods(db, actor)


@router.get('/availability/members')
def availability_members(actor=Depends(get_principal), db=Depends(get_db)):
    return leave.members(db, actor)


@router.post('/availability')
def create_availability(data: dict, actor=Depends(get_principal), db=Depends(get_db)):
    return leave.maintain(db, actor, data)


@router.patch('/availability/{ident}')
def update_availability(ident: str, data: dict, actor=Depends(get_principal), db=Depends(get_db)):
    return leave.maintain(db, actor, data, ident)


@router.delete('/availability/{ident}')
def delete_availability(ident: str, expected_version: int, actor=Depends(get_principal), db=Depends(get_db)):
    return leave.maintain(db, actor, {'expected_version': expected_version}, ident, remove=True)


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
    personal_plan=filters.pop('personal_plan','') in ('1','true','yes')
    for flag in ('mine','include_unassigned'):
        if flag in filters:filters[flag]=filters[flag] in ('1','true','yes')
    rows = TaskService(db,actor).list_tasks(filters)
    if personal_plan:
        from task_center.today_plan import mark_personal_holds
        mark_personal_holds(db, actor, rows)
    return rows

@router.post('/tasks')
def create_task(data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).create_task(data)

@router.post('/tasks/add-todo')
def add_todo(data: personal_work.AddTodo, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    return personal_work.add_todo(db,actor,data)

@router.post('/tasks/record-completed')
def record_completed(data: personal_work.RecordCompleted, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    return personal_work.record_completed(db,actor,data)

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
    task = service.get_task(ident,include_prerequisites=True)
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

@router.post('/tasks/{ident}/dispatch-test')
def dispatch_test(ident: str, data: dict, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    from task_center.task_testing import dispatch
    return dispatch(db, actor, ident, data)

@router.post('/tasks/{ident}/dispatch-development')
def dispatch_development(ident: str, data: dict, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    from task_center.task_testing import dispatch
    return dispatch(db, actor, ident, data, 'development')

@router.post('/tasks/{ident}/dispatch-operations')
def dispatch_operations(ident: str, data: dict, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    from task_center.task_testing import dispatch
    return dispatch(db, actor, ident, data, 'operations')


@router.post('/tasks/{ident}/claim-start')
def claim_start(ident: str, data: personal_work.ClaimStart, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    return personal_work.handle_own(db,actor,ident,data)

@router.post('/tasks/{ident}/submit-own')
def submit_own(ident: str, data: personal_work.SubmitOwn, actor=Depends(get_principal), db=Depends(get_db)) -> dict:
    return personal_work.handle_own(db,actor,ident,data)

@router.post('/tasks/{ident}/replace-dependency')
def replace_dependency(ident:str, data:dependency_replacement.Replacement, actor=Depends(get_principal), db=Depends(get_db)):
    return dependency_replacement.replace(db, actor, ident, data)


@router.post('/tasks/{ident}/retain_delivery')
def retain_delivery(ident:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):
    return TaskService(db,actor).retain_delivery(ident,data)


@router.post('/tasks/{ident}/{action}')
def task_action(ident:str,action:str,data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).action(ident,action,data)

@router.post('/recommendations')
def recommend(data:dict,actor=Depends(get_principal),db=Depends(get_db)):return TaskService(db,actor).recommend(data)

@router.post('/files')
async def upload_file(file:UploadFile=Upload(...),task_id:str|None=Form(None),kind:str=Form('output'),shared:bool=Form(False),sensitive:bool=Form(False),actor=Depends(get_principal),db=Depends(get_db)):
    return await save_upload(db,actor,file,task_id,kind,shared,sensitive)

@router.get('/documents')
def list_documents(actor=Depends(get_principal), db=Depends(get_db)):
    return TaskService(db, actor).list_documents()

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
