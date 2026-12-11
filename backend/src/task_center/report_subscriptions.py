"""个人周报及兼容团队订阅 REST 适配。"""
import re
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.integrations.records import ReportSubscription, ReportSnapshot
from task_center.integrations.personal_reporting import personal_scope, personal_snapshot, check_personal_snapshot
from task_center.integrations.reporting import build_excel, build_word
from task_center.services import serialize

router=APIRouter()


def _values(db,actor,body):
    if not isinstance(body.get('team_id'),str) or not body['team_id']:raise AppError('VALIDATION_ERROR','请选择团队')
    report_type=body.get('report_type') or ('team' if 'recipients' in body else 'personal')
    if report_type not in ('personal','team'):raise AppError('VALIDATION_ERROR','周报类型不正确')
    weekday=body.get('weekday',4);time=body.get('time','17:30');enabled=body.get('enabled',True)
    if type(weekday) is not int or not 0<=weekday<=6 or not isinstance(time,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',time) or type(enabled) is not bool:
        raise AppError('VALIDATION_ERROR','周报周期、时间或启用状态不正确')
    recipients=body.get('recipients',[])
    if not isinstance(recipients,list) or any(not isinstance(r,str) or '@' not in r for r in recipients):raise AppError('VALIDATION_ERROR','收件人须为邮箱地址数组')
    subjects=body.get('subject_user_ids',[actor.id])
    if report_type=='personal':
        if recipients:raise AppError('FORBIDDEN','个人周报只能投递给报告成员本人的已验证邮箱',403)
        if not isinstance(subjects,list) or not 1<=len(subjects)<=500 or any(not isinstance(u,str) or not u for u in subjects):raise AppError('VALIDATION_ERROR','请选择报告成员（最多500人）')
        subjects=list(dict.fromkeys(subjects))
        for ident in subjects:personal_scope(db,actor,body['team_id'],ident)
    else:
        from task_center.extended import _manager_team
        _manager_team(db,actor,body['team_id']);subjects=[]
    return dict(team_id=body['team_id'],report_type=report_type,subject_user_ids=subjects,recipients=recipients,weekday=weekday,time=time,enabled=enabled)


def _can_manage(db,actor,row):
    if actor.role=='admin':return True
    if row.owner_id==actor.id:return True
    try:
        if row.report_type=='personal':
            for ident in row.subject_user_ids:
                if ident==actor.id:return False  # receiving a delegated report does not grant edit rights
                personal_scope(db,actor,row.team_id,ident)
        else:
            from task_center.extended import _manager_team
            _manager_team(db,actor,row.team_id)
        return True
    except AppError:return False


@router.get('/report-subscriptions')
def list_subscriptions(db=Depends(get_db),actor=Depends(get_principal)):
    return [serialize(row) for row in db.scalars(select(ReportSubscription)) if _can_manage(db,actor,row)]


@router.post('/report-subscriptions')
def add_subscription(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    values=_values(db,actor,body)
    row=ReportSubscription(owner_id=actor.id,status='active' if values['enabled'] else 'disabled',**values);db.add(row);db.commit();return serialize(row)


@router.patch('/report-subscriptions/{subscription_id}')
def change_subscription(subscription_id:str,body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    row=db.get(ReportSubscription,subscription_id)
    if not row or not _can_manage(db,actor,row):raise AppError('NOT_FOUND','未找到可管理的订阅',404)
    values=_values(db,actor,dict(serialize(row),**body))
    scope_changed=any(getattr(row,key)!=values[key] for key in ('team_id','subject_user_ids','report_type'))
    for key,value in values.items():setattr(row,key,value)
    if scope_changed:row.last_week=None
    row.last_error='';row.status='active' if row.enabled else 'disabled'
    db.commit();return serialize(row)


@router.get('/reports/personal')
def get_personal(team_id:str,user_id:str|None=None,week_start:str|None=None,snapshot_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    return personal_snapshot(db,actor,team_id,user_id,week_start,snapshot_id=snapshot_id)


@router.post('/reports/personal/generate')
def generate_personal(body:dict,db=Depends(get_db),actor=Depends(get_principal)):
    if not isinstance(body.get('team_id'),str):raise AppError('VALIDATION_ERROR','请选择团队')
    if body.get('user_id') is not None and not isinstance(body['user_id'],str):raise AppError('VALIDATION_ERROR','成员格式不正确')
    return personal_snapshot(db,actor,body['team_id'],body.get('user_id'),body.get('week_start'),True)


@router.get('/reports/personal/export')
def export_personal(team_id:str,user_id:str|None=None,week_start:str|None=None,format:str='xlsx',db=Depends(get_db),actor=Depends(get_principal)):
    if format not in ('xlsx','docx'):raise AppError('VALIDATION_ERROR','周报只支持 Word 或 Excel 导出')
    report=personal_snapshot(db,actor,team_id,user_id,week_start)
    if not report.get('snapshot'):raise AppError('SNAPSHOT_NOT_FOUND','请先生成固定个人周报快照',404)
    content=build_excel(report) if format=='xlsx' else build_word(report)
    mime='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format=='xlsx' else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="personal-{report["week_start"]}.{format}"','X-Content-Type-Options':'nosniff'})


@router.get('/reports/personal/history')
def personal_history(team_id:str,user_id:str|None=None,db=Depends(get_db),actor=Depends(get_principal)):
    subject,projects=personal_scope(db,actor,team_id,user_id or actor.id)
    result=[]
    identifiers=db.scalars(select(ReportSnapshot.id).where(ReportSnapshot.team_id==team_id,ReportSnapshot.subject_user_id==subject.id).order_by(ReportSnapshot.week_start.desc(),ReportSnapshot.created_at.desc())).all()
    for ident in identifiers:
        snapshot=db.get(ReportSnapshot,ident)
        try:check_personal_snapshot(db,actor,snapshot)
        except AppError:continue
        result.append({'snapshot_id':snapshot.id,'week_start':snapshot.week_start,'cutoff':snapshot.cutoff,'subject_user_id':subject.id,'subject_user_name':snapshot.data.get('subject_user_name',subject.name),'report_type':'personal','revision':snapshot.revision,'supersedes_id':snapshot.supersedes_id})
    return result
