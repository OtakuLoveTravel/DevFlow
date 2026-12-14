from copy import deepcopy
from test_extended import ext_ctx,ext_draft
from task_center.core.security import principal_for_user
from task_center.models import Task


def sample():
    return [{'id':'done','status':'accepted','accepted_at':'2026-12-14T02:00:00Z','due_date':'2026-12-14'},
            {'id':'late','status':'accepted','completed_at':'2026-12-13','due_date':'2026-12-12'},
            {'id':'unknown','status':'accepted'},
            {'id':'future','status':'accepted','completed_at':'2026-12-15','due_date':'2026-12-16'},
            {'id':'open','status':'in_progress','due_date':'2026-12-13','blocked_reason':'依赖接口'},
            {'id':'review','status':'pending_review','owner_ids':['me','other']},
            {'id':'paused','status':'paused'}, {'id':'paused-project','status':'accepted','project_status':'paused'},
            {'id':'draft','status':'draft'},{'id':'cancelled','status':'cancelled'}]


def test_closure_rates_match_details_and_skip_invalid_scopes_without_mutation():
    from task_center.task_closure import closure_statistics
    rows=sample();original=deepcopy(rows)
    data=closure_statistics(rows,'me','2026-12-14T04:00:00Z')
    assert (data['closed_count'],data['effective_count'],data['closure_rate'])==(4,6,66.7)
    assert data['open_count']==2 and data['pending_acceptance_count']==1
    assert data['overdue_open_count']==1 and data['blocked_open_count']==1
    assert data['week_closed_count']==1 and data['on_time_closure_rate']==50
    assert set(data['task_ids']['open'])=={'open','review'}
    assert data['task_ids']['pending_acceptance']==['review']
    assert data['unknown_completion_count']==1 and data['future_completion_count']==1
    assert rows==original


def test_zero_denominator_and_beijing_week_boundary():
    from task_center.task_closure import closure_statistics
    empty=closure_statistics([],'me','2026-12-14T00:00:00Z')
    assert empty['closure_rate']==0 and empty['on_time_closure_rate'] is None
    data=closure_statistics([{'id':'boundary','status':'accepted','completed_at':'2026-12-13T16:00:00Z'}],'me','2026-12-14T00:00:00Z')
    assert data['week_closed_count']==1


def test_summary_exposes_current_closure_statistics_on_same_authorized_tasks(ext_ctx):
    from task_center.integrations.reporting import summary
    db,admin,alice,*_=ext_ctx;t=ext_draft(db,admin);task=db.get(Task,t['id']);task.status='pending_review';db.commit()
    report=summary(db,principal_for_user(admin),{})
    assert report['closure']['pending_acceptance_count']==1
    assert report['closure']['effective_count']==len(report['closure']['task_ids']['effective'])
    assert report['totals']['closure_rate']==report['closure']['closure_rate']


def test_invalid_completion_is_unknown_not_future_and_invalid_deadline_is_excluded():
    from task_center.task_closure import closure_statistics
    data=closure_statistics([{'id':'bad','status':'accepted','completed_at':'bad-date','due_date':'2026-99-99'},{'id':'bad-due','status':'accepted','completed_at':'2026-12-14','due_date':'2026-02-30'}],'me','2026-12-14T04:00:00Z')
    assert data['unknown_completion_count']==1 and data['future_completion_count']==0
    assert data['on_time_eligible_count']==0


def test_half_percentage_rounding_matches_web():
    from task_center.task_closure import closure_statistics
    rows=[{'id':str(i),'status':'accepted' if i==0 else 'todo'} for i in range(16)]
    assert closure_statistics(rows)['closure_rate']==6.3


def test_export_formats_include_closure_statistics():
    from task_center.integrations.reporting import build_excel,build_word
    from openpyxl import load_workbook
    from docx import Document
    from io import BytesIO
    report={'tasks':[],'totals':{'closure_rate':66.7,'open_count':2,'pending_acceptance_count':1,'overdue_open_count':1,'week_closed_count':1,'on_time_closure_rate':None},'filters':{},'by_member':[],'by_project':[]}
    excel=load_workbook(BytesIO(build_excel(report)));values=list(excel['统计汇总'].values)
    assert ('任务闭环率（%）',66.7) in values
    word=Document(BytesIO(build_word(report)));text=' '.join(cell.text for table in word.tables for row in table.rows for cell in row.cells)
    assert '任务闭环率' in text and '66.7' in text and '暂无' in text
