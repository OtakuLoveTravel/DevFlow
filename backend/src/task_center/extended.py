"""REST adapters and scheduler for models, reporting, notifications and operations."""
import asyncio
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import threading
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse, FileResponse
from sqlalchemy import select, func, text, update
from sqlalchemy.exc import IntegrityError
from task_center.core.database import get_db, SessionLocal, DATA_DIR
from task_center.core.errors import AppError
from task_center.opc.visibility import require_team_filters, team_key
from task_center.core.security import get_principal, principal_for_user, require_manager
from task_center.models import User, Team, TeamMember, Project, ProjectTeam, ProjectMember, Task, File, AuditEvent
from task_center.services import TaskService, serialize
from task_center.integrations.records import (Setting, MailAccount, Notification, NotificationAttempt, ReportSnapshot, ReportSubscription, Conversation, Message, GenerationRun, GenerationEvent, DraftMeta, DraftRevision, ExportJob, now, uid)
from task_center.integrations.reporting import summary, build_excel, build_word, SHANGHAI, export_authorization, check_export_authorization, period_bucket, display_time, enrich_weekly_report
from task_center.integrations.mail import REPORT_PREFIXES, enqueue_notification, account_view, encrypt_secret, allowed_mail_hosts, send_message, process_outbox, route_account
from task_center.integrations.providers import model_config, public_config, config_defaults, resolve_provider, stream_provider
from task_center.integrations.assistant import conversation_for, run_for, start_run, recover_generation_runs, cancel_generation
from task_center.integrations import retention
from task_center.integrations.operations import create_backup, latest_backup, operation_status, preview_restore

router=APIRouter(prefix='/api/v1')
logger=logging.getLogger(__name__)
_scheduler_lock=threading.Lock()


def register_models():
    return True


def _audit(db,actor,action,details):
    db.add(AuditEvent(actor_id=actor.id,action=action,details=details))


def _manager_team(db,actor,team_id):
    require_manager(actor)
    team=db.get(Team,team_id)
    if not team: raise AppError('NOT_FOUND','未找到团队',404)
    if actor.role!='admin' and team.manager_id!=actor.id:
        member=db.scalar(select(TeamMember).where(TeamMember.team_id==team_id,TeamMember.user_id==actor.id,TeamMember.role.in_(['manager','supervisor'])))
        if not member: raise AppError('FORBIDDEN','无权管理该团队',403)
    return team


def report_team(db, actor, team_id):
    if actor.role != 'viewer' or actor.agent_id:
        return _manager_team(db, actor, team_id)
    team = db.get(Team, team_id)
    if not team:
        raise AppError('NOT_FOUND','未找到团队',404)
    return team


def _owned_account(db,actor,account_id):
    require_manager(actor)
    account=db.get(MailAccount,account_id)
    if not account or account.owner_id!=actor.id: raise AppError('NOT_FOUND','未找到本人的发信账号',404)
    if actor.role!='admin' and (account.secret_env or account.secret_file or account.oauth_client_secret_env): raise AppError('FORBIDDEN','部署凭证引用仅组织管理员可维护和使用',403)
    return account


def initialize_from_environment():
    """Called after schema creation and optional demo seed; never sends mail."""
    with SessionLocal() as db:
        if os.getenv('LLM_BASE_URL') and not db.get(Setting,'model_config'):
            db.add(Setting(key='model_config',value=config_defaults()))
        admin=db.scalar(select(User).where(User.role=='admin',User.active==True))
        email=os.getenv('SMTP_FROM','').strip() or os.getenv('SMTP_USERNAME','').strip()
        if admin and email and os.getenv('SMTP_HOST'):
            # 登录开关可能改变可选管理员。原部署邮箱保留原所有者及状态，其他人的个人邮箱独立维护。
            existing=db.scalar(select(MailAccount.id).where(
                func.lower(func.trim(MailAccount.email)) == email.lower(),
                (MailAccount.owner_id == admin.id) | (MailAccount.secret_env == 'SMTP_PASSWORD')))
            if not existing:
                teams=list(db.scalars(select(Team)).all())
                account=MailAccount(owner_id=admin.id,email=email,name='已配置邮箱',smtp_host=os.getenv('SMTP_HOST'),smtp_port=int(os.getenv('SMTP_PORT','465')),security='tls' if os.getenv('SMTP_SECURITY','ssl') in ('ssl','tls') else 'starttls',auth_type='password',secret_env='SMTP_PASSWORD',team_ids=[t.id for t in teams],status='unverified')
                db.add(account); db.flush()
                for team in teams:
                    if not team.default_mail_account_id: team.default_mail_account_id=account.id
        db.commit()


@router.get('/reports/summary')
def reports_summary(start:str|None=None,end:str|None=None,team_id:str|None=None,project_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal),customer_id:str|None=None,mine:bool=False,status:str|None=None,compact:bool=False):
    return summary(db,actor,locals_filters(start=start,end=end,team_id=team_id,project_id=project_id,customer_id=customer_id,mine=mine,status=status),compact=compact)


def locals_filters(**kwargs): return {k:v for k,v in kwargs.items() if v is not None and v!=''}


def require_complete_team_scope(db,actor,team_id):
    from task_center.integrations.report_authorization import ReportAccess

    projects=list(db.scalars(select(ProjectTeam.project_id).where(ProjectTeam.team_id==team_id)))
    if not projects or actor.role=='admin': return sorted(projects)
    access = ReportAccess(db, actor, [])
    if not access.manages_projects(team_id, projects):
        raise AppError('SNAPSHOT_SCOPE_INCOMPLETE','生成团队报告需要管理该团队全部项目。当前可预览已授权范围。',403)
    return sorted(projects)


def weekly_members(data,start,next_start):
    """Classify the captured snapshot only, never fetch newer task contents."""
    period = dict(start=start, end=next_start, cutoff=data.get('cutoff'),
                  next_end=(date.fromisoformat(next_start)+timedelta(days=7)).isoformat())
    groups = {'completed': [], 'carryover': [], 'scheduled': []}
    for task in data.get('tasks', []):
        bucket = period_bucket(task, period)
        if bucket:
            groups[bucket].append(task)
    data['carryover'] = groups['carryover']
    data['next_week'] = groups['scheduled']
    data['blocked_tasks'] = [t for t in data['carryover'] if t.get('blocked_reason')]
    categories = dict(accepted=groups['completed'], blocked=data['blocked_tasks'],
                      carryover=data['carryover'], next_week=data['next_week'])
    # 个人快照已按执行关系筛过，保留共同执行和改派前交付的工作。
    personal = data.get('report_type') == 'personal'
    data['members'] = []
    for item in data.get('by_member', []):
        rows = {key: [t for t in tasks if personal or t.get('assignee_id') == item.get('user_id')]
                for key, tasks in categories.items()}
        data['members'].append(dict(item, **rows))
    return data


_DEFAULT_WEEKLY_RECIPIENTS=object()


def weekly_snapshot(db,actor,team_id,week_start=None,recipients=_DEFAULT_WEEKLY_RECIPIENTS,generate=False,recalculate=False,snapshot_id=None,refresh_reason='',*,with_details=True):
    team=(_manager_team if generate else report_team)(db,actor,team_id)
    delivery_warning=''
    manager=db.get(User,team.manager_id)
    if generate:
        if recipients is _DEFAULT_WEEKLY_RECIPIENTS:
            default_address=manager.email if manager else None
            if not default_address or not default_address.strip():
                recipients=[]
                delivery_warning='团队负责人尚未配置收件邮箱，已生成周报快照，未创建邮件投递。'
            else:recipients=[default_address]
        if not isinstance(recipients,list) or any(not isinstance(address,str) or not re.fullmatch(r'[^@\s]+@[^@\s]+',address) for address in recipients):
            raise AppError('VALIDATION_ERROR','周报收件人须为有效邮箱地址数组，不可包含空值')
    from task_center.report_dates import weekly_start
    start=weekly_start(week_start)
    end=start+timedelta(days=7); next_start=end.isoformat()
    key=f'{team_id}:{start.isoformat()}'
    from task_center.integrations.records import latest_snapshot
    from task_center.integrations.reporting import task_report_view
    # 点开明确的历史版本时，不再额外读取和解码当前最新版正文。
    previous=None if snapshot_id and not (recalculate or refresh_reason) else latest_snapshot(db,key)
    recalculate = recalculate or bool(refresh_reason)
    snapshot=db.get(ReportSnapshot,snapshot_id) if snapshot_id else (None if recalculate else previous)
    if snapshot_id and (not snapshot or snapshot.snapshot_key.split(":revision:")[0]!=key):raise AppError("NOT_FOUND","报告版本不存在",404)
    revision=(previous.revision+1) if recalculate and previous else 1
    if recalculate and previous:key=f"{key}:revision:{revision}"
    if generate: complete_projects=require_complete_team_scope(db,actor,team_id)
    if snapshot:
        from task_center.integrations.report_authorization import ReportAccess
        visible=ReportAccess(db, actor, [snapshot.data]).check_weekly_snapshot(snapshot)
        data=dict(task_report_view(visible),snapshot_id=snapshot.id,snapshot=True,cutoff=snapshot.cutoff)
    else:
        data=summary(db,actor,{'team_id':team_id,'start':start.isoformat(),'end':next_start})
        data['team_id']=team_id; data['team_name']=team.name; data['week_start']=start.isoformat(); data['snapshot']=False; data['cutoff']=now()
        if generate:
            data['_authorization']=export_authorization(db,actor,data)
            data['_team_project_ids']=complete_projects
            if refresh_reason and previous:
                from task_center.integrations.reporting import same_report_facts
                if same_report_facts(previous.data, data):
                    return weekly_snapshot(db, actor, team_id, week_start, snapshot_id=previous.id, with_details=with_details)
                data['recalculation_reason'] = refresh_reason
            snapshot=ReportSnapshot(revision=revision,supersedes_id=previous.id if recalculate and previous else None,snapshot_key=key,team_id=team_id,week_start=start.isoformat(),cutoff=data['cutoff'],data=data,created_by=actor.id)
            db.add(snapshot); db.flush(); data=dict(data,snapshot_id=snapshot.id,snapshot=True)
    if generate:
        account=route_account(db,team_id=team_id)
        for address in list(dict.fromkeys(recipients)):
            user=db.scalar(select(User).where(User.email==address))
            if not user: raise AppError('RECIPIENT_UNVERIFIED','周报收件人必须是已登记且已授权的成员')
            if not manager or address!=manager.email:
                if not db.scalar(select(TeamMember).where(TeamMember.team_id==team_id,TeamMember.user_id==user.id,TeamMember.role.in_(['manager','supervisor']))): raise AppError('FORBIDDEN','周报仅可发送给获准的对应主管',403)
            dedupe=f'weekly:{key}:{address.lower()}'
            if not db.scalar(select(Notification).where(Notification.dedupe_key==dedupe)):
                ready=bool(account and account.status=='active' and account.verified_at and user.email_verified)
                from task_center.integrations.weekly_mail import render_weekly_email
                body=render_weekly_email(data)
                db.add(Notification(dedupe_key=dedupe,team_id=team_id,snapshot_id=snapshot.id,account_id=account.id if account else None,recipient=address,recipient_user_id=user.id,subject=f'{team.name} 周报 {start.isoformat()}',body=body,status='pending' if ready else 'preview',error='' if ready else '发件人或收件人未验证，仅预览'))
        db.commit()
    if snapshot:data.update(revision=snapshot.revision,supersedes_id=snapshot.supersedes_id,recalculation_reason=data.get('recalculation_reason', "重新生成" if snapshot.supersedes_id else ""))
    data.setdefault('report_type','team')
    if with_details:
        weekly_members(data,start.isoformat(),next_start)
        data=enrich_weekly_report(data)
    if delivery_warning:data['delivery_warning']=delivery_warning
    return {k:v for k,v in data.items() if not k.startswith('_')}


@router.get('/reports/weekly')
def get_weekly(team_id:str,week_start:str|None=None,snapshot_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    return weekly_snapshot(db,actor,team_id,week_start,snapshot_id=snapshot_id)


@router.get('/reports/weekly/history')
def weekly_history(team_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.report_authorization import ReportAccess, history_rows

    report_team(db, actor, team_id)
    snapshots = history_rows(db, team_id, None, 'weekly')
    if not snapshots:
        return []
    access = ReportAccess(db, actor, (s.data for s in snapshots))
    rows = []
    for snapshot in snapshots:
        try:
            start = date.fromisoformat(snapshot.week_start)
            start -= timedelta(days=start.weekday())
            if snapshot.snapshot_key.split(':revision:')[0] != f'{team_id}:{start}':
                continue
            access.check_weekly_snapshot(snapshot)
        except (AppError, ValueError):
            continue
        rows.append(dict(snapshot_id=snapshot.id, week_start=snapshot.week_start, cutoff=snapshot.cutoff,
                         revision=snapshot.revision, supersedes_id=snapshot.supersedes_id, report_type='team'))
    return rows


@router.post('/reports/weekly/generate')
def generate_weekly(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.report_delivery import REPORT_SNAPSHOT_LOCK
    with REPORT_SNAPSHOT_LOCK:
        return weekly_snapshot(db,actor,body.get('team_id'),body.get('week_start'),body.get('recipients',_DEFAULT_WEEKLY_RECIPIENTS),True)


@router.get('/reports/weekly/export')
def export_weekly(team_id:str,week_start:str|None=None,format:str='xlsx',db=Depends(get_db),
                  actor=Depends(get_principal),snapshot_id:str|None=None) -> Response:
    if format not in ('xlsx','docx'): raise AppError('VALIDATION_ERROR','周报只支持 Word 或 Excel 导出')
    report=weekly_snapshot(db,actor,team_id,week_start,snapshot_id=snapshot_id)
    if not report.get('snapshot'): raise AppError('SNAPSHOT_NOT_FOUND','该周尚未生成固定快照，请先生成周报',404)
    _audit(db,actor,'weekly_export',{'team_id':team_id,'week_start':report['week_start'],'snapshot_id':report['snapshot_id'],'format':format}); db.commit()
    content=build_excel(report) if format=='xlsx' else build_word(report)
    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format=='xlsx' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="weekly-{report["week_start"]}.{format}"','X-Content-Type-Options':'nosniff'})


def _export_report(db,actor,filters):
    return summary(db,actor,dict(filters))


@router.get('/exports')
def export_now(format:str='xlsx', task_id:str|None=None, task_ids:str|None=None, start:str|None=None,
               end:str|None=None, team_id:str|None=None, project_id:str|None=None,
               db=Depends(get_db), actor=Depends(get_principal), customer_id:str|None=None,
               mine:bool=False, status:str|None=None, mine_history:bool=False,
               task_scope:str|None=None, type:str|None=None, q:str|None=None, assignee_id:str|None=None,
               claimable:bool=False, unassigned_only:bool=False, quick_filter:str|None=None,
               date_field:str|None=None, date_start:str|None=None, date_end:str|None=None):
    if (claimable or unassigned_only or quick_filter or date_field or date_start or date_end) and not task_ids:
        raise AppError('VALIDATION_ERROR','请重新选择要导出的任务')
    if format not in ('xlsx','docx'): raise AppError('VALIDATION_ERROR','只支持 Word 或 Excel 导出')
    filters = locals_filters(task_id=task_id, task_ids=task_ids, start=start, end=end, team_id=team_id,
                             project_id=project_id, customer_id=customer_id, mine=mine, status=status,
                             mine_history=mine_history or None, task_scope=task_scope, type=type, q=q,
                             assignee_id=assignee_id, claimable=claimable or None,
                             unassigned_only=unassigned_only or None, quick_filter=quick_filter,
                             date_field=date_field, date_start=date_start, date_end=date_end)
    # SQLite 的 SELECT 不自动开启读事务。筛选、前置、授权与明细取同一快照。
    connection = db.connection()
    snapshot = (task_ids is not None and connection.dialect.name=='sqlite'
                and not connection.connection.driver_connection.in_transaction)
    if snapshot:
        connection.exec_driver_sql('BEGIN')
    report = summary(db, actor, filters, list_export=task_ids is not None)
    if snapshot:
        db.commit()  # 结束本次只读快照，审计单独写入，避免并发更新时升级读锁。
    _audit(db,actor,'export',{'format':format,'filters':filters,'task_ids':[t['id'] for t in report['tasks']]})
    db.commit()
    content=build_excel(report) if format=='xlsx' else build_word(report)
    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format=='xlsx' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="task-report.{format}"','X-Content-Type-Options':'nosniff'})


@router.post('/exports/jobs')
def create_export_job(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    fmt=body.get('format','xlsx')
    if fmt not in ('xlsx','docx'): raise AppError('VALIDATION_ERROR','导出格式不正确')
    filters=body.get('filters') or {}; report=_export_report(db,actor,dict(filters)); report['_authorization']=export_authorization(db,actor,report)
    report['_scope']=team_key(actor.id, report['_authorization'])
    job=ExportJob(owner_id=actor.id,format=fmt,filters=filters,task_ids=[t['id'] for t in report['tasks']],report_data=report); db.add(job); db.commit()
    return {k:v for k,v in serialize(job).items() if k!='report_data'}


def _check_export_job(db, actor, job, *, access=None):
    require_team_filters(job.filters or {})
    captured = {t['id'] for t in job.report_data.get('tasks', ())}
    if job.owner_id != actor.id or set(job.task_ids or ()) != captured:
        raise AppError('EXPORT_SCOPE_CHANGED','导出范围已变化，请重新生成',403)
    check_export_authorization(db, actor, job.report_data, access=access)


@router.get('/exports/jobs')
def list_export_jobs(db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.report_authorization import ReportAccess
    jobs = list(db.scalars(select(ExportJob).where(ExportJob.owner_id==actor.id).order_by(ExportJob.created_at.desc())))
    if not jobs:
        return []
    # 清单中也含原筛选条件和任务 ID。按当前读者一次加载所有引用，拒绝的历史项不返回元数据。
    access = ReportAccess(db, actor, (job.report_data for job in jobs))
    visible = []
    for job in jobs:
        try:
            _check_export_job(db, actor, job, access=access)
        except AppError:
            continue
        visible.append({k:v for k,v in serialize(job).items() if k!='report_data'})
    return visible


@router.get('/exports/jobs/{job_id}/download')
def download_export_job(job_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    job=db.get(ExportJob,job_id)
    if not job or job.owner_id!=actor.id: raise AppError('NOT_FOUND','未找到导出',404)
    _check_export_job(db,actor,job)
    if job.status!='complete': raise AppError('EXPORT_NOT_READY','导出尚未完成',409)
    return FileResponse(DATA_DIR/'snapshots'/job.storage_key,filename=f'task-report.{job.format}',headers={'X-Content-Type-Options':'nosniff'})


def _validate_subscription(body):
    weekday=body.get('weekday',4); stamp=body.get('time','17:30'); recipients=body.get('recipients',[])
    if type(weekday) is not int or not 0<=weekday<=6 or not isinstance(stamp,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',stamp):
        raise AppError('VALIDATION_ERROR','周报周期或时间不正确')
    if not isinstance(recipients,list) or any(not isinstance(x,str) or '@' not in x for x in recipients):raise AppError('VALIDATION_ERROR','收件人须为邮箱地址数组')


from task_center.report_subscriptions import router as personal_reports_router
router.include_router(personal_reports_router)
from task_center.stage_reports import router as stage_reports_router
router.include_router(stage_reports_router)


@router.get('/mail-accounts')
def list_mail_accounts(db=Depends(get_db),actor=Depends(get_principal)):
    require_manager(actor)
    return [account_view(a) for a in db.scalars(select(MailAccount).where(MailAccount.owner_id==actor.id))]


def _mail_values(db,actor,body):
    if actor.role!='admin' and any(body.get(key) for key in ('secret_env','secret_file','oauth_client_secret_env')): raise AppError('FORBIDDEN','普通主管只能保存自己的加密授权，不可引用部署密钥',403)
    allowed={'email','name','smtp_host','smtp_port','security','auth_type','secret_env','secret_file','oauth_token_url','oauth_client_id','oauth_client_secret_env','team_ids'}
    data={k:v for k,v in body.items() if k in allowed}
    if data.get('security')=='ssl': data['security']='tls'
    if data.get('security','starttls') not in ('tls','starttls'): raise AppError('VALIDATION_ERROR','只支持 TLS 和 STARTTLS')
    if data.get('auth_type','password') not in ('password','oauth2'): raise AppError('VALIDATION_ERROR','邮箱授权方式无效')
    if data.get('email') and ('@' not in data['email'] or '\n' in data['email'] or '\r' in data['email']): raise AppError('VALIDATION_ERROR','发件地址不正确')
    if data.get('smtp_host') and data['smtp_host'].lower() not in allowed_mail_hosts(db): raise AppError('MAIL_HOST_FORBIDDEN','SMTP 主机不在出口允许名单')
    if 'smtp_port' in data and (not isinstance(data['smtp_port'],int) or not 1<=data['smtp_port']<=65535): raise AppError('VALIDATION_ERROR','SMTP 端口不正确')
    for team_id in data.get('team_ids',[]): _manager_team(db,actor,team_id)
    if body.get('secret'): data['encrypted_secret']=encrypt_secret(body['secret'])
    return data


@router.post('/mail-accounts')
def add_mail_account(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    require_manager(actor); data=_mail_values(db,actor,body)
    if not data.get('email') or not data.get('smtp_host'): raise AppError('VALIDATION_ERROR','请填写发件地址和 SMTP 主机')
    row=MailAccount(owner_id=actor.id,**data); db.add(row); _audit(db,actor,'mail_account_create',{'email':row.email}); db.commit(); return account_view(row)


@router.patch('/mail-accounts/{account_id}')
def change_mail_account(account_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center import organization
    if body.get('set_default_team_id') or body.get('project_id'):
        organization.begin_write(db,actor)
    row=_owned_account(db,actor,account_id); data=_mail_values(db,actor,body)
    if 'status' in body:
        if body['status'] not in ('disabled','active'): raise AppError('VALIDATION_ERROR','邮箱状态无效')
        if body['status']=='active' and not row.verified_at: raise AppError('MAIL_UNVERIFIED','请先发送测试邮件验证账号')
        row.status=body['status']
    if any(k in data and getattr(row,k)!=v for k,v in data.items() if k in ('email','smtp_host','smtp_port','security','auth_type','secret_env','secret_file','encrypted_secret')): row.status='unverified'; row.verified_at=None
    for key,value in data.items(): setattr(row,key,value)
    if body.get('set_default_team_id'):
        team=organization.managed_target(db,actor,Team,body['set_default_team_id'])
        organization.set_sender(db,actor,team,row.id)
    if body.get('project_id'):
        project=organization.managed_target(db,actor,Project,body['project_id'])
        organization.set_sender(db,actor,project,row.id)
    db.commit(); return account_view(row)


@router.post('/mail-accounts/{account_id}/test')
def test_mail_account(account_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    row=_owned_account(db,actor,account_id)
    if row.smtp_host.lower() not in allowed_mail_hosts(db): raise AppError('MAIL_HOST_FORBIDDEN','SMTP 出口未获准')
    try:
        send_message(row,row.email,'研发任务中心：邮箱验证测试','这是发信账号所有者请求的测试邮件。系统仅发送到当前账号本人，不读取收件箱。')
        row.status='active'; row.verified_at=now(); row.last_error=''
        owner=db.get(User,row.owner_id)
        if owner and owner.email.lower()==row.email.lower(): owner.email_verified=True
    except AppError as exc:
        row.last_error=exc.message; db.commit(); raise
    _audit(db,actor,'mail_test',{'account_id':row.id,'recipient':row.email}); db.commit(); return dict(account_view(row),sent=True)


def _notification_view(row):
    data = serialize(row)
    if row.dedupe_key.startswith(REPORT_PREFIXES):
        # 通知权限只用于核对投递，正文一律从报告接口按现时权限读取。
        data.pop('body', None)
    return data


@router.get('/notifications')
def list_notifications(db=Depends(get_db),actor=Depends(get_principal)):
    svc=TaskService(db,actor); rows=[]
    query=select(Notification)
    if actor.role!='admin':
        projects=select(ProjectMember.project_id).where(ProjectMember.user_id==actor.id)
        query=query.where(Notification.task_id.is_(None) | Notification.task_id.in_(
            select(Task.id).where(Task.project_id.in_(projects))))
    for row in db.scalars(query.order_by(Notification.created_at.desc()).limit(500)):
        allowed=row.recipient_user_id==actor.id
        if actor.role=='admin': allowed=True
        elif actor.role=='manager' and row.team_id:
            try: _manager_team(db,actor,row.team_id); allowed=True
            except AppError: pass
        if allowed:
            data = _notification_view(row)
            if row.task_id and row.dedupe_key.startswith('task:') and not svc.can_access(db.get(Task, row.task_id)):
                data.pop('body', None)
            data['attempts_history']=[serialize(a) for a in db.scalars(select(NotificationAttempt).where(NotificationAttempt.notification_id==row.id).order_by(NotificationAttempt.created_at))]; rows.append(data)
    return rows


def _manage_notification(db,actor,notification_id):
    row=db.get(Notification,notification_id,populate_existing=True)
    if not row: raise AppError('NOT_FOUND','未找到通知',404)
    _manager_team(db,actor,row.team_id)
    if row.task_id:
        TaskService(db,actor)._load(row.task_id)
    return row


@router.post('/notifications/{notification_id}/retry')
def retry_notification(notification_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.report_delivery import prepare_report_retry, retryable_report

    TaskService(db,actor).write_lock()
    row = db.get(Notification, notification_id, populate_existing=True)
    sub = db.get(ReportSubscription, row.subscription_id, populate_existing=True) if row and row.subscription_id else None
    if sub and sub.self_service:
        if sub.owner_id != actor.id or row.recipient_user_id != actor.id or row.task_id:
            raise AppError('NOT_FOUND', '未找到可重试的通知', 404)
        if not retryable_report(row.status, row.sent_at, row.locked_until):
            raise AppError('INVALID_TRANSITION', '本次报告投递不能直接重发', 409)
    else:
        row=_manage_notification(db,actor,notification_id)
    if row.status in ('sent','sending','uncertain'): raise AppError('INVALID_TRANSITION','已发送或结果不确定的通知不能直接重发',409)
    if row.task_id:
        from task_center.integrations.mail import prepare_task_retry
        prepare_task_retry(db,row)
    elif row.dedupe_key.startswith(REPORT_PREFIXES):
        prepare_report_retry(db, row)
        if sub and sub.self_service:
            snapshot = db.get(ReportSnapshot, row.snapshot_id)
            if snapshot.week_start == (sub.last_month or sub.last_week or sub.last_day):
                sub.status, sub.last_error = 'active', ''
    row.status='pending'; row.next_attempt_at=None; row.error=''; db.commit(); return _notification_view(row)


@router.post('/notifications/{notification_id}/resolve')
def resolve_notification(notification_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    TaskService(db,actor).write_lock()
    row=_manage_notification(db,actor,notification_id)
    if row.status != 'uncertain' or (row.locked_until and row.locked_until > now()):
        raise AppError('INVALID_TRANSITION', '只有投递结束且结果不确定的通知才能人工核对', 409)
    sent = body.get('sent')
    if type(sent) is not bool:
        raise AppError('VALIDATION_ERROR', '请明确确认邮件是否已发送')
    row.status = 'sent' if sent else 'failed'
    row.sent_at = now() if sent else None
    row.locked_until = None
    row.error = '主管已核对发送结果'
    _audit(db, actor, 'notification_resolve', {'notification_id': row.id, 'sent': sent})
    db.commit()
    return _notification_view(row)


@router.get('/model-config')
def get_model_config(db=Depends(get_db),actor=Depends(get_principal)):
    data=public_config(db)
    if actor.role!='admin':
        data['providers']=[{k:v for k,v in p.items() if k in ('name','models','configured')} for p in data['providers']]
        for key in ('allowed_hosts',): data.pop(key,None)
    return data


@router.put('/model-config')
def update_model_config(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    if actor.role!='admin' or actor.agent_id: raise AppError('FORBIDDEN','仅组织管理员可配置模型',403)
    if not isinstance(body.get('providers'),list): raise AppError('VALIDATION_ERROR','providers 须为数组')
    if any(k in json.dumps(body).lower() for k in ('"api_key":','"secret":')): raise AppError('VALIDATION_ERROR','模型密钥只能引用环境变量或密钥文件')
    names=[]
    for p in body['providers']:
        if p.get('name') not in ('openai','anthropic') or p.get('name') in names: raise AppError('VALIDATION_ERROR','供应商须为不重复的 openai/anthropic')
        names.append(p['name'])
        parsed=urlparse(p.get('base_url',''))
        if not parsed.hostname or parsed.hostname not in body.get('allowed_hosts',[]): raise AppError('MODEL_HOST_FORBIDDEN','模型地址须加入允许名单')
        if not isinstance(p.get('models',[]),list) or any(not isinstance(m,str) or not m.strip() for m in p.get('models',[])): raise AppError('VALIDATION_ERROR','模型名单不正确')
        if p.get('api_mode','responses') not in ('responses','messages','chat_completions'): raise AppError('VALIDATION_ERROR','API 模式不正确')
    if not isinstance(body.get('timeout_seconds',60),int) or not 1<=body.get('timeout_seconds',60)<=300 or not isinstance(body.get('max_concurrency',2),int) or not 1<=body.get('max_concurrency',2)<=4: raise AppError('VALIDATION_ERROR','超时须为1–300秒，并发须为1–4')
    grants=body.get('sensitive_grants',[])
    if not isinstance(grants,list): raise AppError('VALIDATION_ERROR','敏感材料批准规则须为数组')
    for grant in grants:
        if not isinstance(grant,dict) or set(grant)!={'project_id','provider'} or grant.get('provider') not in names or not db.get(Project,grant.get('project_id')): raise AppError('VALIDATION_ERROR','敏感材料规则必须绑定有效项目和供应商')
    clean={k:body[k] for k in ('providers','default_provider','default_model','timeout_seconds','max_concurrency','allowed_hosts','allow_sensitive') if k in body}
    clean['sensitive_grants']=grants
    clean['providers']=[{k:v for k,v in p.items() if k in ('name','base_url','models','api_key_env','api_key_file','api_mode')} for p in body['providers']]
    row=db.get(Setting,'model_config')
    if row: row.value=clean
    else: db.add(Setting(key='model_config',value=clean))
    _audit(db,actor,'model_config_update',{'providers':names}); db.commit(); return public_config(db)


@router.post('/model-config/test')
def test_model_config(body:dict|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    if actor.role!='admin': raise AppError('FORBIDDEN','仅管理员可测试模型',403)
    config=model_config(db); body=body or {}; provider,model=resolve_provider(config,body.get('provider'),body.get('model'))
    db.commit(); output=''
    for event in stream_provider(config,provider,model,[{'role':'user','content':'Reply with OK. This is a connection test without business data.'}],tools=False):
        if event['type']=='text_delta': output+=event['text']
    return {'ok':True,'provider':provider['name'],'model':model,'message':output[:500]}


@router.get('/conversations')
def list_conversations(db=Depends(get_db),actor=Depends(get_principal)):
    return [serialize(c) for c in db.scalars(select(Conversation).where(Conversation.owner_id==actor.id).order_by(Conversation.updated_at.desc()))]


@router.post('/conversations')
def create_conversation(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    project_id=body.get('project_id')
    if project_id:
        projects=TaskService(db,actor).get_visible_projects()
        if project_id not in [(p.get('id') if isinstance(p,dict) else p.id) for p in projects]: raise AppError('FORBIDDEN','无权访问会话项目',403)
    from task_center.models import Customer
    customer_id=body.get('customer_id')
    if customer_id=='':customer_id=None
    if customer_id is not None and (not isinstance(customer_id,str) or not db.get(Customer,customer_id)):
        raise AppError('VALIDATION_ERROR','请选择有效客户')
    team_id=body.get('owner_team_id')
    if team_id and not db.scalar(select(ProjectTeam).where(ProjectTeam.project_id==project_id,ProjectTeam.team_id==team_id)): raise AppError('VALIDATION_ERROR','团队未获项目授权')
    row=Conversation(owner_id=actor.id,title=str(body.get('title','新会话'))[:200],project_id=project_id,customer_id=customer_id,owner_team_id=team_id,provider=body.get('provider'),model=body.get('model')); db.add(row); db.commit(); return serialize(row)


@router.patch('/conversations/{conversation_id}/context')
def update_conversation_context(conversation_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    """本人显式更改客户；未锁定草稿通过服务层版本更新，整批原子提交。"""
    from task_center.integrations.assistant import write_lock
    from task_center.models import Customer
    write_lock(db)
    conversation=conversation_for(db,actor,conversation_id)
    if actor.agent_id:raise AppError('FORBIDDEN','会话客户上下文仅可由本人修改',403)
    service=TaskService(db,actor)
    if conversation.project_id and not service.project_access(conversation.project_id):raise AppError('FORBIDDEN','当前会话项目授权已失效',403)
    if set(body)!={'customer_id'}:raise AppError('VALIDATION_ERROR','会话上下文仅支持明确设置客户',400)
    customer_id=body['customer_id']
    if customer_id=='':customer_id=None
    if customer_id is not None and (not isinstance(customer_id,str) or not db.get(Customer,customer_id)):raise AppError('VALIDATION_ERROR','请选择有效客户',400)
    if db.scalar(select(GenerationRun.id).where(GenerationRun.conversation_id==conversation.id,GenerationRun.status.in_(['pending','running']))):raise AppError('CONVERSATION_BUSY','会话正在生成，请停止并等待结束后再更改客户',409)
    previous={key:(key in db.info,db.info.get(key)) for key in ('defer_commit','draft_write_source')}
    db.info['defer_commit']=True;db.info['draft_write_source']='conversation_context'
    counts={'updated_drafts':0,'skipped_drafts':0,'skipped_locked':0,'skipped_non_draft':0,'skipped_missing':0,'unchanged_drafts':0}
    try:
        changed=conversation.customer_id!=customer_id
        conversation.customer_id=customer_id
        from task_center.integrations.records import AssistantDraft
        from task_center.integrations.staging import validate_payload
        for staged in db.scalars(select(AssistantDraft).where(AssistantDraft.conversation_id==conversation.id)):
            if staged.materialized_task_id:counts['skipped_non_draft']+=1;continue
            if 'customer_id' in (staged.locked_fields or []):counts['skipped_locked']+=1;continue
            if staged.payload.get('customer_id')==customer_id:counts['unchanged_drafts']+=1;continue
            staged.payload=validate_payload(db,actor,conversation,{**staged.payload,'customer_id':customer_id})
            staged.version+=1;staged.updated_at=now();counts['updated_drafts']+=1
        for meta in db.scalars(select(DraftMeta).where(DraftMeta.conversation_id==conversation.id).order_by(DraftMeta.task_id)):
            task=db.get(Task,meta.task_id)
            if not task:counts['skipped_missing']+=1;continue
            if task.status!='draft':counts['skipped_non_draft']+=1;continue
            if 'customer_id' in (meta.locked_fields or []):counts['skipped_locked']+=1;continue
            if conversation.project_id and task.project_id!=conversation.project_id:raise AppError('FORBIDDEN','草稿项目与当前会话不一致，未进行同步',403)
            if task.customer_id==customer_id:counts['unchanged_drafts']+=1;continue
            service.update_task(task.id,{'customer_id':customer_id,'expected_version':task.version})
            counts['updated_drafts']+=1
        counts['skipped_drafts']=counts['skipped_locked']+counts['skipped_non_draft']+counts['skipped_missing']
        if changed or counts['updated_drafts']:
            conversation.updated_at=now()
            _audit(db,actor,'conversation.context.customer',{'conversation_id':conversation.id,'customer_id':customer_id,**counts})
        db.commit()
        return {**serialize(conversation),**counts}
    except Exception:
        db.rollback()
        raise
    finally:
        for key,(existed,value) in previous.items():
            if existed:db.info[key]=value
            else:db.info.pop(key,None)


@router.get('/conversations/{conversation_id}')
def get_conversation(conversation_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    c=conversation_for(db,actor,conversation_id); data=serialize(c)
    data['messages']=[serialize(m) for m in db.scalars(select(Message).where(Message.conversation_id==c.id).order_by(Message.created_at))]
    data['runs']=[serialize(r) for r in db.scalars(select(GenerationRun).where(GenerationRun.conversation_id==c.id).order_by(GenerationRun.created_at))]
    drafts=[]; svc=TaskService(db,actor)
    for d in db.scalars(select(DraftMeta).where(DraftMeta.conversation_id==c.id)):
        try: drafts.append(dict(svc.get_task(d.task_id),draft_id=d.id,locked_fields=d.locked_fields))
        except AppError: continue
    from task_center.integrations.staging import list_staged
    data['drafts']=list_staged(db,actor,c)+drafts; return data


@router.post('/conversations/{conversation_id}/messages')
def add_message(conversation_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    c=conversation_for(db,actor,conversation_id); content=body.get('content','')
    if not isinstance(content,str) or not content.strip() or len(content)>100000: raise AppError('VALIDATION_ERROR','消息内容不能为空且须少于100000字符')
    file_ids=body.get('file_ids',[])
    if not isinstance(file_ids,list) or len(file_ids)>20: raise AppError('VALIDATION_ERROR','最多引用20个附件')
    svc=TaskService(db,actor)
    for fid in file_ids:
        f=db.get(File,fid)
        if not f or not svc.file_access(f): raise AppError('NOT_FOUND','附件不可访问',404)
    db.execute(text('BEGIN IMMEDIATE'))
    logical_id=body.get('request_id') or uid()
    existing=db.scalar(select(GenerationRun).where(GenerationRun.conversation_id==c.id,GenerationRun.logical_id==logical_id).order_by(GenerationRun.created_at))
    if existing:
        previous=db.get(Message,existing.message_id)
        if previous.content!=content or previous.file_ids!=file_ids: raise AppError('IDEMPOTENCY_KEY_REUSED','相同消息请求编号不能用于不同内容',409)
        return {'run_id':existing.id,'message_id':existing.message_id,'status':existing.status}
    config=model_config(db)
    count=db.scalar(select(func.count()).select_from(GenerationRun).where(GenerationRun.status.in_(['pending','running'])))
    if count>=config.get('max_concurrency',2): raise AppError('RATE_LIMITED','当前模型调用已达到并发上限，请稍后重试',429)
    user_msg=Message(conversation_id=c.id,role='user',content=content,file_ids=file_ids); output=Message(conversation_id=c.id,role='assistant',content='',file_ids=[]); db.add_all([user_msg,output]); db.flush()
    provider=body.get('provider') or c.provider or config.get('default_provider','openai'); model=body.get('model') or c.model or config.get('default_model','')
    run=GenerationRun(conversation_id=c.id,message_id=user_msg.id,output_message_id=output.id,logical_id=logical_id,provider=provider,model=model); db.add(run); c.updated_at=now(); db.commit(); start_run(run.id)
    return {'run_id':run.id,'message_id':user_msg.id,'status':'pending'}


@router.get('/conversations/{conversation_id}/runs/{run_id}/events')
async def stream_events(conversation_id:str,run_id:str,request:Request,after:int=0,db=Depends(get_db),actor=Depends(get_principal)):
    run_for(db,actor,conversation_id,run_id)
    if actor.delegated_by:
        # MCP 请求按序号追读，避免在工具调用中保持浏览器 SSE 长连接。
        events = db.scalars(select(GenerationEvent).where(
            GenerationEvent.run_id==run_id, GenerationEvent.sequence>after
        ).order_by(GenerationEvent.sequence).limit(100)).all()
        return {'events':[{'sequence':e.sequence,'type':e.type,'data':e.data} for e in events],
                'after':events[-1].sequence if events else after, 'status':db.get(GenerationRun,run_id).status}
    header=request.headers.get('last-event-id','')
    if header.isdigit(): after=max(after,int(header))
    db.commit()
    async def events():
        position=after
        while True:
            if await request.is_disconnected(): break
            with SessionLocal() as current:
                user=current.get(User,actor.id)
                if not user or not user.active:
                    yield 'event: error\ndata: '+json.dumps({'code':'UNAUTHENTICATED','message':'账号已禁用'})+'\n\n'; break
                run=current.get(GenerationRun,run_id)
                pending=list(current.scalars(select(GenerationEvent).where(GenerationEvent.run_id==run_id,GenerationEvent.sequence>position).order_by(GenerationEvent.sequence)))
                terminal=not run or run.status in ('complete','error','stopped')
                payload=[(e.sequence,e.type,e.data) for e in pending]
            for seq,typ,data in payload:
                position=seq; yield f'id: {seq}\nevent: {typ}\ndata: '+json.dumps(data,ensure_ascii=False)+'\n\n'
            if terminal: break
            yield ': keepalive\n\n'; await asyncio.sleep(.25)
    return StreamingResponse(events(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})


@router.post('/conversations/{conversation_id}/runs/{run_id}/stop')
def stop_generation(conversation_id:str,run_id:str,db=Depends(get_db),actor=Depends(get_principal)):
    run=run_for(db,actor,conversation_id,run_id)
    if run.status in ('pending','running'): run.cancelled=True
    db.commit(); cancel_generation(run_id); return serialize(run)


@router.post('/conversations/{conversation_id}/runs/{run_id}/retry')
def retry_generation(conversation_id:str,run_id:str,db=Depends(get_db),actor=Depends(get_principal),body:dict|None=None):
    from task_center.integrations.assistant import write_lock
    write_lock(db)
    old=run_for(db,actor,conversation_id,run_id)
    active=db.scalar(select(GenerationRun.id).where(
        GenerationRun.conversation_id==conversation_id,GenerationRun.logical_id==old.logical_id,
        GenerationRun.status.in_(['pending','running'])).limit(1))
    if active: raise AppError('GENERATION_RUNNING','请先停止正在生成的请求',409)
    config=model_config(db)
    options=body or {}
    provider=options.get('provider',old.provider)
    model=options.get('model',old.model)
    if not all(isinstance(value,str) and value.strip() for value in (provider,model)):
        raise AppError('MODEL_NOT_ALLOWED','请选择管理员允许使用的模型',400)
    resolve_provider(config,provider,model)
    count=db.scalar(select(func.count()).select_from(GenerationRun).where(GenerationRun.status.in_(['pending','running'])))
    if count>=config.get('max_concurrency',2): raise AppError('RATE_LIMITED','当前模型调用已达到并发上限，请稍后重试',429)
    output=Message(conversation_id=conversation_id,role='assistant',content='',file_ids=[]); db.add(output); db.flush()
    run=GenerationRun(conversation_id=conversation_id,message_id=old.message_id,output_message_id=output.id,logical_id=old.logical_id,provider=provider,model=model); db.add(run); db.commit(); start_run(run.id); return {'run_id':run.id,'status':'pending'}


@router.patch('/drafts/{draft_id}')
def edit_draft(draft_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.records import AssistantDraft
    from task_center.integrations.staging import edit_staged
    from task_center.integrations.assistant import write_lock
    write_lock(db)
    staged=db.get(AssistantDraft,draft_id)
    if staged:
        patch=body.get('patch') or {k:v for k,v in body.items() if k!='expected_version'}
        result=edit_staged(db,actor,staged,patch,body.get('expected_version'));db.commit();return result
    meta=db.get(DraftMeta,draft_id) or db.scalar(select(DraftMeta).where(DraftMeta.task_id==draft_id))
    if not meta: raise AppError('NOT_FOUND','未找到草稿',404)
    if meta.conversation_id: conversation_for(db,actor,meta.conversation_id)
    TaskService(db,actor).get_task(meta.task_id)
    task=db.get(Task,meta.task_id)
    if task.status!='draft': raise AppError('INVALID_TRANSITION','已发布工单不能再通过草稿接口修改',409)
    patch=body.get('patch') or {k:v for k,v in body.items() if k!='expected_version'}
    db.info['defer_commit']=True
    result=TaskService(db,actor).update_task(task.id,dict(patch,expected_version=body.get('expected_version')))
    db.commit(); db.refresh(meta); return dict(result,locked_fields=meta.locked_fields)


@router.post('/drafts/confirm')
def confirm_drafts(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.integrations.records import AssistantDraft
    from task_center.integrations.staging import confirm_staged
    from task_center.integrations.assistant import write_lock
    write_lock(db)
    ids=body.get('draft_ids');versions=body.get('versions',{})
    if not isinstance(ids,list) or not ids or len(ids)>100 or any(not isinstance(i,str) for i in ids) or not isinstance(versions,dict):raise AppError('VALIDATION_ERROR','请选择最多100条建议')
    prior=db.info.get('defer_commit');db.info['defer_commit']=True
    try:
        results=[]
        for ident in dict.fromkeys(ids):
            row=db.get(AssistantDraft,ident)
            if not row:raise AppError('NOT_FOUND','未找到暂存建议',404)
            results.append(confirm_staged(db,actor,row,versions.get(ident)))
        db.commit();return results
    except Exception:
        db.rollback();raise
    finally:
        if prior is None:db.info.pop('defer_commit',None)
        else:db.info['defer_commit']=prior


def _publication_row(service, ident):
    """预检和保存点内复查使用相同分类。只有可见的真实发布才返回成功回执。"""
    from task_center.models import PlanVersion, TaskEvent
    from task_center.services import recycled
    db = service.db
    task = service._load(ident)
    conversation_id = db.scalar(select(DraftMeta.conversation_id).where(DraftMeta.task_id == ident))
    if conversation_id:
        conversation_for(db,service.actor,conversation_id)
    if recycled(task):
        raise AppError('TASK_RECYCLED','任务已回收，请先恢复或从选择中移除',409)
    if task.status == 'draft':
        return task, None
    # 旧版可能只保留首次发布计划。导入计划、本人补录和直接终止的草稿不能据状态推定曾发布。
    published = (not task.recorded_by_self and (
        db.scalar(select(TaskEvent.id).where(TaskEvent.task_id == ident, TaskEvent.action == 'publish').limit(1))
        or (not task.source_batch_id and db.scalar(select(PlanVersion.id).where(
            PlanVersion.task_id == ident, PlanVersion.version == 1, PlanVersion.reason == '初始发布计划')))))
    if not published:
        raise AppError('PUBLISH_NOT_APPLICABLE','该记录没有草稿发布凭据，请从选择中移除',409)
    return task, dict(task_id=ident,ok=True,task=service.get_task(ident),already_published=True)


@router.post('/drafts/publish')
def publish_drafts(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    if actor.agent_id:raise AppError('FORBIDDEN','仅成员本人可确认发布任务',403)
    ids=body.get('task_ids',[]); versions=body.get('versions',{})
    if (not isinstance(ids,list) or len(ids)>100 or any(not isinstance(i,str) for i in ids)
            or not isinstance(versions,dict)):
        raise AppError('VALIDATION_ERROR','请选择最多100条草稿')
    results=[]
    # 助手兼容接口保留逐行结果。暂停项导致整个批次撤回，不能先提交前面的任务。
    service = TaskService(db, actor)
    service.write_lock()
    prior = db.info.get('defer_commit', False)
    db.info['defer_commit'] = True
    try:
        # 在任何写入之前核对可见性和整批限制，重复 ID 也只按进入事务时的状态分类。
        existing = {}
        blocked = None
        for tid in dict.fromkeys(ids):
            try:
                source, receipt = _publication_row(service,tid)
                if receipt:
                    existing[tid] = receipt
                elif not blocked and (service.manages(source) or service.viewer_author(source)):
                    if db.get(Project, source.project_id).status == 'paused':
                        raise AppError('PROJECT_PAUSED','项目已暂停，请保留草稿，恢复后再发布',409)
                    service._require_assignee(source, source.assignee_id)
            except AppError as exc:
                if exc.code in ('PROJECT_PAUSED', 'ASSIGNMENT_BLOCKED'):
                    blocked = exc
                else:
                    existing[tid] = dict(task_id=tid, ok=False, code=exc.code, message=exc.message)
        if blocked:
            if not prior:
                db.rollback()
            return [existing.get(i) or dict(task_id=i, ok=False, code=blocked.code, message=blocked.message)
                    for i in ids]
        for tid in ids:
            if tid in existing:
                results.append(existing[tid])
                continue
            try:
                with db.begin_nested():
                    task, receipt = _publication_row(service,tid)
                    if receipt:
                        results.append(receipt)
                        continue
                    # 写锁内先拒绝旧版本，防止 _mutate 的冲突回滚越过单行保存点。
                    version = versions.get(tid)
                    if type(version) is int and task.version != version:
                        raise AppError('VERSION_CONFLICT','任务已被更新，请刷新后重试',409)
                    result=service.action(tid,'publish',{'expected_version':version})
                    results.append({'task_id':tid,'ok':True,'task':result})
            except AppError as exc:
                if exc.code in ('PROJECT_PAUSED', 'ASSIGNMENT_BLOCKED'):
                    db.rollback()
                    return [existing.get(i) or dict(task_id=i, ok=False, code=exc.code, message=exc.message)
                            for i in ids]
                results.append({'task_id':tid,'ok':False,'code':exc.code,'message':exc.message})
        if not prior:
            db.commit()
        return results
    except Exception:
        db.rollback()
        raise
    finally:
        db.info['defer_commit'] = prior


@router.get('/operations/status')
def get_operation_status(db=Depends(get_db),actor=Depends(get_principal)):
    if actor.role!='admin': raise AppError('FORBIDDEN','仅组织管理员可查看运维状态',403)
    return operation_status(db)


def _require_operations_admin(actor):
    if actor.role != 'admin' or actor.agent_id:
        raise AppError('FORBIDDEN', '仅组织管理员可管理数据保留与备份', 403)


@router.get('/operations/logs')
def operation_logs(operator: str = '', task: str = '', action: str = '', start: str = '', end: str = '',
                   order: str = 'desc', page: int = 1, size: int = 20,
                   db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.integrations.operation_logs import search
    _require_operations_admin(actor)
    return search(db, operator, task, action, start, end, order, page, size)


@router.put('/operations/retention')
def save_retention(payload: dict, db=Depends(get_db), actor=Depends(get_principal)):
    _require_operations_admin(actor)
    return retention.save(db, actor, payload)


@router.get('/operations/backups/{backup_id}/files')
def backup_files(backup_id: str, db=Depends(get_db), actor=Depends(get_principal)):
    _require_operations_admin(actor)
    return retention.snapshot_files(db, backup_id)


@router.post('/operations/cleanup/preview')
def cleanup_preview(db=Depends(get_db), actor=Depends(get_principal)):
    _require_operations_admin(actor)
    return retention.cleanup(db, actor)


@router.post('/operations/cleanup')
def cleanup_execute(payload: dict, db=Depends(get_db), actor=Depends(get_principal)):
    _require_operations_admin(actor)
    if not isinstance(payload.get('token'), str) or not payload['token']:
        raise AppError('PREVIEW_REQUIRED', '请先预览清理范围')
    return retention.cleanup(db, actor, payload['token'])


@router.post('/operations/backup')
def backup_operation(db=Depends(get_db),actor=Depends(get_principal)):
    if actor.role!='admin': raise AppError('FORBIDDEN','仅组织管理员可创建备份',403)
    return create_backup(db,actor)


@router.get('/operations/backups')
def list_backups(db=Depends(get_db),actor=Depends(get_principal)):
    if actor.role!='admin': raise AppError('FORBIDDEN','仅组织管理员可查看备份',403)
    latest = latest_backup(db)
    return [latest] if latest else []


@router.post('/operations/backups/{backup_id}/restore-preview')
def preview_backup_restore(backup_id: str, db=Depends(get_db), actor=Depends(get_principal)):
    if actor.role != 'admin':
        raise AppError('FORBIDDEN', '仅组织管理员可试恢复备份', 403)
    return preview_restore(db, backup_id)


def _process_export_jobs():
    with SessionLocal() as db:
        for stale in db.scalars(select(ExportJob).where(ExportJob.status=='running',ExportJob.locked_until<now())): stale.status='pending'
        db.commit()
        jobs=list(db.scalars(select(ExportJob).where(ExportJob.status=='pending').limit(3)))
        ids=[j.id for j in jobs]
    for job_id in ids:
        with SessionLocal() as db:
            claimed=db.execute(update(ExportJob).where(ExportJob.id==job_id,ExportJob.status=='pending').values(status='running',locked_until=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()))
            db.commit()
            if claimed.rowcount!=1: continue
            job=db.get(ExportJob,job_id); user=db.get(User,job.owner_id)
            try:
                if not user: raise AppError('FORBIDDEN','导出用户不存在',403)
                actor=principal_for_user(user); svc=TaskService(db,actor)
                _check_export_job(db,actor,job)
                report=job.report_data
                data=build_excel(report) if job.format=='xlsx' else build_word(report)
                key=f'{job.id}.{job.format}'; temporary=DATA_DIR/'snapshots'/(key+'.tmp'); temporary.write_bytes(data); temporary.replace(DATA_DIR/'snapshots'/key)
                job.storage_key=key; job.status='complete'; job.completed_at=now(); _audit(db,actor,'export_job',{'job_id':job.id,'filters':job.filters})
            except AppError as exc: job.status='failed'; job.error=exc.message
            except Exception: job.status='failed'; job.error='导出失败，请管理员查看日志'
            job.locked_until=None; db.commit()


def _process_subscriptions():
    from task_center.integrations.report_delivery import deliver_period, due_periods, record_period_error, schedule_fingerprint
    current = datetime.now(SHANGHAI)
    with SessionLocal() as db:
        ids = list(db.scalars(select(ReportSubscription.id).filter_by(enabled=True)))
    for sid in ids:
        with SessionLocal() as db:
            sub = db.get(ReportSubscription, sid)
            if not sub or not sub.enabled:
                continue
            schedule = schedule_fingerprint(sub)
            for period in due_periods(sub, current):
                db.refresh(sub)
                if schedule != schedule_fingerprint(sub):
                    break
                try:
                    deliver_period(db, sub, period)
                except AppError as exc:
                    if not record_period_error(db, sid, schedule, period, exc):
                        break
                    logger.warning('Report subscription failed subscription_id=%s period=%s code=%s', sid, period, exc.code)
                db.refresh(sub)
                if schedule != schedule_fingerprint(sub):
                    break


def scheduler_tick():
    if not _scheduler_lock.acquire(blocking=False): return
    try:
        _process_subscriptions(); _process_export_jobs(); process_outbox()
    except Exception:
        logger.exception('Scheduler tick failed')
    try:
        from task_center.material_policy import expire_due
        with SessionLocal() as db:
            expire_due(db)
            retention.run_due(db)
    except Exception:
        logger.exception('Retention scheduler failed')
    try:
        if os.getenv("TASK_CENTER_OPC_ENABLED")=="1" and os.getenv("TASK_CENTER_OPC_AUTOMATION")=="1":
            from task_center.opc.events import cycle
            cycle(SessionLocal)
    except Exception:
        logger.exception('Personal scheduler tick failed')
    finally:
        _scheduler_lock.release()
