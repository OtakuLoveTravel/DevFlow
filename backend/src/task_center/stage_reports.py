"""报告中心与订阅共用快照，浏览器只接收正文和可核对的阶段明细。"""
from fastapi import APIRouter, Depends
from fastapi.responses import Response

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal
from task_center.integrations.report_autosave import autosave_report
from task_center.integrations.report_delivery import REPORT_SNAPSHOT_LOCK
from task_center.integrations.stage_reporting import stage_history, stage_report
from task_center.models import AuditEvent

router = APIRouter(prefix='/reports/stage')


def _public(report):
    from task_center.integrations.stage_english import localized_report
    report = localized_report(report)
    fields = ('cadence', 'report_type', 'team_id', 'team_name', 'subject_user_id', 'subject_user_name',
              'start', 'end', 'next_end', 'cutoff', 'snapshot', 'snapshot_id', 'revision', 'supersedes_id',
              'can_generate', 'can_export', 'stage', 'subscription')
    return {key: report[key] for key in fields if key in report}


@router.get('')
def preview(team_id: str, report_type: str = 'personal', cadence: str = 'weekly', user_id: str | None = None,
            date: str | None = None, snapshot_id: str | None = None,
            db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    return _public(stage_report(db, actor, team_id, report_type, cadence, user_id, date, snapshot_id))


@router.post('/generate')
def generate(body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    with REPORT_SNAPSHOT_LOCK:
        report = stage_report(db, actor, body.get('team_id'), body.get('report_type', 'personal'),
                              body.get('cadence', 'weekly'), body.get('user_id'), body.get('date'), generate=True)
    return _public(report)


@router.post('/autosave')
def autosave(body: dict, db=Depends(get_db), actor=Depends(get_principal)) -> dict:
    return _public(autosave_report(db, actor, body))


@router.get('/history')
def history(team_id: str, report_type: str = 'personal', cadence: str = 'weekly', user_id: str | None = None,
            db=Depends(get_db), actor=Depends(get_principal)) -> list[dict]:
    return stage_history(db, actor, team_id, report_type, cadence, user_id)


@router.get('/export')
def export(team_id: str, report_type: str = 'personal', cadence: str = 'weekly', user_id: str | None = None,
           date: str | None = None, snapshot_id: str | None = None, format: str = 'docx',
           db=Depends(get_db), actor=Depends(get_principal)) -> Response:
    from task_center.integrations.stage_exports import build_stage_excel, build_stage_word

    if format not in ('xlsx', 'docx'):
        raise AppError('VALIDATION_ERROR', '阶段报告支持 Word 或 Excel 导出')
    if cadence == 'daily':
        from task_center.integrations.daily_reporting import DailyScope
        if format != 'docx' or not snapshot_id:
            raise AppError('VALIDATION_ERROR', '日报仅支持导出已保存的 Word 快照')
        report = DailyScope(db, actor, team_id, report_type, user_id).report(date, snapshot_id)
        report.update(cadence='daily', start=report['date'], can_export=report['snapshot'])
    else:
        report = stage_report(db, actor, team_id, report_type, cadence, user_id, date, snapshot_id)
    if not report['can_export']:
        raise AppError('SNAPSHOT_NOT_FOUND', '请先生成固定报告快照', 404)
    content = build_stage_excel(report) if format == 'xlsx' else build_stage_word(report)
    db.add(AuditEvent(actor_id=actor.id, action='stage_export',
                      details=dict(team_id=team_id, cadence=cadence, snapshot_id=report['snapshot_id'], format=format)))
    db.commit()
    mime = ('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if format == 'xlsx'
            else 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
    filename = f'{report_type}-{cadence}-{report["start"]}.{format}'
    return Response(content, media_type=mime, headers={'Content-Disposition': f'attachment; filename="{filename}"',
                                                       'X-Content-Type-Options': 'nosniff'})
