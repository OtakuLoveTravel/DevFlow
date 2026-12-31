"""G10 历史日期只在读取端规范化，区间左闭右开，截止当日仍未到期。"""
from datetime import date, timedelta
from io import BytesIO
from docx import Document
from openpyxl import load_workbook
import pytest

from task_center.core.security import principal_for_user
from task_center.integrations.reporting import build_excel, build_word, enrich_weekly_report, report_day, summary
from task_center.models import Task
from test_api import api_ctx
from test_extended import ext_ctx, ext_draft
from test_rule_f08 import reopen, redo
from test_rule_r01 import finished
from test_ticket_workflow import draft


@pytest.mark.parametrize('raw,valid',[
    ('2020-12-31',True),('20201231',True),('2020-W53-4',True),
    ('2020-12-30T16:00:00Z',True),('2020-12-31T23:59:59+08:00',True),
    ('2020-02-30',False),(None,False),('',False),('9999-12-31T23:59:59Z',False)])
def test_overview_closure_and_export_share_days(ext_ctx,raw,valid):
    db,admin,*_=ext_ctx
    key=ext_draft(db,admin)['id']
    task=db.get(Task,key)
    task.due_date=raw
    task.status='todo'
    task.created_at='2020-12-28T00:00:00Z'
    db.commit()
    actor=principal_for_user(admin)
    def read():
        return summary(db,actor,dict(start='2020-12-31',end='2021-01-01'))
    report=read()
    assert report['totals']['overdue']==report['closure']['overdue_open_count']==int(valid)
    assert report['totals']['on_time_denominator']==int(valid)
    weekly=enrich_weekly_report(dict(report,week_start='2020-12-28',cutoff='2021-01-02T12:00:00Z'))
    assert weekly['weekly_totals']['overdue']==int(valid)
    task.status='accepted'
    task.accepted_at='2020-12-31T15:59:59Z'
    db.commit()
    closed=read()
    totals=closed['totals']
    assert totals['on_time_numerator']==totals['on_time_denominator']==int(valid)
    assert closed['closure']['on_time_closed_count']==int(valid) and totals['overdue']==0
    assert totals['invalid_due_date_count']==int(not valid and bool(raw))
    assert totals['missing_due_date_count']==int(not raw)
    assert closed['tasks'][0]['due_date']==raw
    if not valid:
        title='截止日期异常' if raw else '未设截止日期'
        book=load_workbook(BytesIO(build_excel(closed)),read_only=True)
        assert dict(book['统计汇总'].values)[title]==1
        book.close()
        assert title in ' '.join(cell.text for table in Document(BytesIO(build_word(closed))).tables
                                 for row in table.rows for cell in row.cells)
    db.refresh(task)
    assert task.due_date==raw


@pytest.mark.parametrize('style',['%Y-%m-%d','%Y%m%d','%G-W%V-%u'])
def test_equivalent_bounds_and_no_write_relaxation(api_ctx,style):
    c,login,factory,_=api_ctx
    task,_=finished(c,login,'development')
    day=date.fromisoformat(report_day(task['accepted_at']))
    def query(start,end):
        return c.get('/api/v1/reports/summary',params=dict(compact=True,start=start,end=end))
    result=query(day.strftime(style),(day+timedelta(days=1)).strftime(style))
    assert result.status_code==200
    assert result.json()['totals']['accepted_in_period']==1
    assert result.json()['filters']['start']==day.isoformat()
    assert query((day-timedelta(days=1)).strftime(style),day.strftime(style)).json()['totals']['accepted_in_period']==0
    assert query(day.isoformat(),day.strftime(style)).status_code==400
    assert query('2026-02-30','2026-03-02').status_code==400
    for invalid in ('20261228','2026-W53-1','2026-02-30','2026-12-28T16:00:00Z'):
        assert draft(c,due_date=invalid).status_code==400


def test_midnight_time_boundaries_reopen_and_reaccept(api_ctx):
    c,login,factory,_=api_ctx
    task,_=finished(c,login,'development')
    with factory() as db:
        row=db.get(Task,task['id'])
        row.due_date='2020-12-30T16:00:00Z'
        row.accepted_at='2020-12-31T16:00:00Z'
        db.commit()
    def read():
        response=c.get('/api/v1/reports/summary',params={'start':'20201231','end':'2021-01-02'})
        assert response.status_code==200
        return response.json()['totals']
    assert read()['on_time_numerator']==0 and read()['on_time_denominator']==1
    returned=reopen(c,task)
    assert read()['overdue']==1
    redo(c,returned)
    assert read()['overdue']==0 and read()['on_time_numerator']==0


def test_maximum_date_is_not_incremented(api_ctx):
    c,login,factory,_=api_ctx
    task,_=finished(c,login,'development')
    with factory() as db:
        db.get(Task,task['id']).due_date='9999-12-31'
        db.commit()
    assert c.get('/api/v1/reports/summary').json()['totals']['on_time_denominator']==0
    assert c.get('/api/v1/reports/weekly',params=dict(team_id='team',week_start='9999-12-31')).status_code==400


def test_list_export_and_overview_match_legacy_week_and_bad_day(api_ctx):
    from test_rule_g06 import download
    from test_rule_r02 import new
    c,login,factory,_=api_ctx
    login('admin')
    task=new(c,'旧截止日核对')
    for raw,expected in [('2020-W53-4',200),('20201231',200),('2020-02-30',404),(None,404)]:
        with factory() as db:
            db.get(Task,task['id']).due_date=raw
            db.commit()
        report=c.get('/api/v1/reports/summary').json()
        assert report['totals']['overdue']==int(expected==200)
        assert download(c,[task],quick_filter='overdue').status_code==expected


@pytest.mark.parametrize('value,closed,future',[
    ('2020-12-31',1,0),('20201231',1,0),('2020-W53-4',1,0),
    ('2020-12-30T16:00:00Z',1,0),('2020-12-30T16:00:01Z',0,1),('2020-02-30T16:00:00Z',0,0)])
def test_completion_day_at_local_midnight(value,closed,future):
    from task_center.task_closure import closure_statistics
    row=dict(id='a',status='accepted',completed_at=value,due_date='20201231')
    result=closure_statistics([row],as_of='2020-12-30T16:00:00Z')
    assert result['week_closed_count']==result['on_time_closed_count']==closed
    assert result['future_completion_count']==future
    assert result['unknown_completion_count']==1-closed-future
