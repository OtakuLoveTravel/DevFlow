"""G11 一份周报快照的专用导出、报告中心、邮件正文及附件角色一致。"""
from copy import deepcopy
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
import pytest

from task_center.integrations.records import ReportSnapshot
from task_center.integrations.report_delivery import report_document, report_email
from task_center.integrations.reporting import report_day
from task_center.models import ProjectMember, Task
from test_api import api_ctx
from test_personal_work import completed
from test_rule_f07 import record
from test_rule_f11 import assigned
from test_ticket_workflow import TASKS, action

REPORTS='/api/v1/reports/'


def proxy(c,login,participated=False,summary='现场材料',request='g11-proxy'):
    login('admin')
    row=assigned(c)
    login('bob')
    sent=action(c,row,'submit-own',summary=summary,request_id=request,
                record_for=dict(record,participated=participated))
    login('admin')
    delivery,=c.get(TASKS+'/'+row['id']+'/deliveries').json()
    return action(c,sent,'accept',delivery_id=delivery['id'],attribution_confirmed=True)


def word(raw):
    doc=Document(BytesIO(raw))
    return '\n'.join([p.text for p in doc.paragraphs]+
                     [cell.text for table in doc.tables for row in table.rows for cell in row.cells])


def spreadsheet(raw):
    book=load_workbook(BytesIO(raw))
    assert all(cell.data_type!='f' for sheet in book for row in sheet for cell in row)
    return [list(row) for sheet in book for row in sheet.values]


def snapshot(c,login,scope,task):
    login('bob' if scope=='personal' else 'admin')
    args=dict(report_type=scope,cadence='weekly',date=report_day(task['accepted_at']),team_id='team')
    result=c.post(REPORTS+'stage/generate',json=args)
    assert result.is_success,result.text
    fixed=result.json()
    return fixed,dict(args,snapshot_id=fixed['snapshot_id'])


@pytest.mark.parametrize('scope',['personal','team'])
@pytest.mark.parametrize('locale',['zh-CN','en-US'])
def test_same_week_all_renderers_and_fixed_scope(api_ctx,scope,locale):
    c,login,factory,_=api_ctx
    task=proxy(c,login)
    fixed,args=snapshot(c,login,scope,task)
    assert fixed['stage']['totals']['completed']==int(scope=='team')
    dedicated='personal' if scope=='personal' else 'weekly'
    ref=dict(team_id='team',week_start=fixed['start'],snapshot_id=fixed['snapshot_id'])
    detail=c.get(REPORTS+dedicated,params=ref).json()
    roles={m['user_id']:m['contribution_counts'] for m in detail['member_analysis']}
    assert roles['bob']==dict(primary=0,participant=0,record_only=1)
    if scope=='team':
        assert roles['alice']['primary']==1
    else:
        assert set(roles)=={'bob'}
    labels=['主办完成','共同参与','仅代录']
    for fmt in ('docx','xlsx'):
        response=c.get(REPORTS+dedicated+'/export',params=dict(ref,format=fmt))
        assert response.status_code==200
        text=word(response.content) if fmt=='docx' else str(spreadsheet(response.content))
        assert all(k in text for k in labels) and task['title'] in text
    if locale=='en-US':
        labels=['Primary completions','Participated','Recorded only']
    with factory() as db:
        original=deepcopy(db.get(ReportSnapshot,args['snapshot_id']).data)
        db.get(Task,task['id']).title='快照后修改的说明'
        db.get(Task,task['id']).assignee_id='bob'
        db.commit()
    channels=[]
    for fmt in ('docx','xlsx'):
        response=c.get(REPORTS+'stage/export',params=dict(args,format=fmt),headers={'Accept-Language':locale})
        assert response.status_code==200
        if fmt=='docx':
            channels.append(word(response.content))
        else:
            rows=spreadsheet(response.content)
            assert any(row[1:4]==labels for row in rows)
            assert any(row[:4]==['bob',0,0,1] for row in rows)
            channels.append(str(rows))
    with factory() as db:
        saved=db.get(ReportSnapshot,args['snapshot_id'])
        document=report_document(saved,locale)
        channels.extend([report_email(saved,locale),document.html,word(document.docx)])
        assert report_email(saved,locale)==channels[-3]
        assert report_document(saved,locale).html==document.html
        assert saved.data==original
    for text in channels:
        assert all(k in text for k in labels) and task['title'] in text
        assert record['source'] not in text and record['reason'] not in text
        assert '快照后修改的说明' not in text
        if locale=='en-US':
            assert '仅代录' not in text


def test_mixed_roles_personal_work_and_revoke(api_ctx):
    c,login,factory,_=api_ctx
    first=proxy(c,login)
    proxy(c,login,True,request='g11-participant')
    login('bob')
    assert c.post(TASKS+'/record-completed',json=completed()).is_success
    fixed,args=snapshot(c,login,'personal',first)
    assert fixed['stage']['totals']['completed']==2
    response=c.get(REPORTS+'stage/export',params=dict(args,format='xlsx'))
    assert any(row[:4]==['bob',0,1,1] for row in spreadsheet(response.content))
    with factory() as db:
        db.delete(db.query(ProjectMember).filter_by(user_id='bob',project_id='project').one())
        db.commit()
    for fmt in ('xlsx','docx'):
        assert c.get(REPORTS+'stage/export',params=dict(args,format=fmt)).status_code in (403,404)


def test_legacy_delivery_disclosed_without_updating_snapshot(api_ctx):
    c,login,factory,_=api_ctx
    task=proxy(c,login)
    fixed,args=snapshot(c,login,'team',task)
    with factory() as db:
        saved=db.get(ReportSnapshot,args['snapshot_id'])
        legacy=deepcopy(saved.data)
        for row in legacy['tasks']:
            for delivery in row['deliveries']:
                delivery.pop('attribution',None)
                delivery['summary']='代录只是历史文字'
        saved.data=legacy
        db.commit()
        for locale,note in [('zh-CN','未区分'),('en-US','did not distinguish')]:
            document=report_document(saved,locale)
            assert all(note in part for part in (report_email(saved,locale),document.html,word(document.docx)))
        assert saved.data==legacy
    response=c.get(REPORTS+'stage/export',params=dict(args,format='xlsx'))
    assert '未区分' in str(spreadsheet(response.content))


def test_monthly_outputs_do_not_inherit_weekly_roles(api_ctx):
    c,login,factory,_=api_ctx
    task=proxy(c,login)
    params=dict(team_id='team',report_type='team',cadence='monthly',date=report_day(task['accepted_at']))
    result=c.post(REPORTS+'stage/generate',json=params)
    assert result.is_success, result.text
    params['snapshot_id']=result.json()['snapshot_id']
    with factory() as db:
        snapshot=db.get(ReportSnapshot,params['snapshot_id'])
        mail=report_document(snapshot,'zh-CN')
        assert '仅代录' not in mail.html+word(mail.docx)+report_email(snapshot)
    sheet=c.get(REPORTS+'stage/export',params=dict(params,format='xlsx'))
    assert '仅代录' not in str(spreadsheet(sheet.content))
