"""F07 按版本标明代录，主办、参与和代录按任务互斥。"""
from copy import deepcopy
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from docx import Document
from openpyxl import load_workbook

from task_center.integrations.reporting import enrich_weekly_report, summary, build_excel, build_word, report_day
from task_center.models import User, ProjectMember
from task_center.integrations.reporting import export_authorization, check_export_authorization
from task_center.core.errors import AppError
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.report_authorization import ReportAccess, history_rows
from task_center.core.security import principal_for_user
from test_api import api_ctx
from test_rule_f11 import assigned, post
from test_rule_r04 import downgrade
from test_ticket_workflow import TASKS, action

record = dict(worker_id='alice', reason='现场无登录', source='脱敏回单第23号', participated=False)


def reports(factory,done,user=None):
    end=date.fromisoformat(report_day(done['accepted_at']))+timedelta(days=1)
    start=(end-timedelta(days=7)).isoformat()
    with factory() as db:
        data=summary(db,principal_for_user(db.get(User,user or 'admin')),
                     dict(start=start,end=end.isoformat(),personal_user_id=user))
        return enrich_weekly_report(dict(data,week_start=start,report_type='personal' if user else 'team',
                                         subject_user_id=user))


@pytest.mark.parametrize('participated,method,tested',[(False,'submit-own',False),(True,'submit',False),(False,'submit',True)])
def test_proxy_counts_and_exports(api_ctx,participated,method,tested):
    c,login,f,_=api_ctx
    login('admin')
    assert c.patch('/api/v1/users/alice',json={'active':False}).is_success
    t=assigned(c)
    login('bob')
    t=action(c,action(c,t,'start'),'progress',progress=75)
    if tested:
        t=action(c,t,'record_test',note='独立复测通过')
    args=dict(summary='已提交现场复测',record_for=dict(record,participated=participated))
    if method=='submit-own':
        args['request_id']='record-23'
    sent=action(c,t,method,**args)
    assert sent['requires_attribution_review']
    if method=='submit-own':
        assert action(c,t,method,**args)['version']==sent['version']
    login('admin')
    d,=c.get(TASKS+'/'+t['id']+'/deliveries').json()
    assert d['created_by']=='bob' and d['attribution']['worker_id']=='alice'
    assert post(c,sent,'accept').status_code==409
    done=action(c,sent,'accept',delivery_id=d['id'],attribution_confirmed=True)
    data=reports(f,done)
    assert data['weekly_totals']['completed']==1
    rows={r['user_id']:r for r in data['member_analysis']}
    participated=participated or tested
    assert rows['alice']['contribution_counts']['primary']==1
    assert rows['bob']['contribution_counts']==dict(primary=0,participant=int(participated),record_only=int(not participated))
    mine=reports(f,done,'bob')
    assert mine['weekly_totals']['completed']==int(participated)
    assert len(mine.get('recorded_tasks',[]))==int(not participated)
    assert '脱敏回单第23号' not in str(data)
    for view in (data,mine):
        wb=load_workbook(BytesIO(build_excel(view)),read_only=True)
        rows=list(wb['成员任务分析'].values)
        assert rows[0][-3:]==('主办完成','共同参与','仅代录')
        assert any(r[-3:]==(0,int(participated),int(not participated)) for r in rows[1:])
        document=Document(BytesIO(build_word(view)))
        assert any('仅代录' in p.text and '主办完成' in p.text for p in document.paragraphs)
    legacy=deepcopy(data)
    for task in legacy['tasks']:
        for delivery in task['deliveries']:
            delivery.pop('attribution',None)
            delivery['summary']='代录只是旧文字'
    for row in legacy['member_analysis']:
        row.pop('contribution_counts')
        row.pop('recorded_tasks')
    before=deepcopy(legacy)
    legacy_book=load_workbook(BytesIO(build_excel(legacy)))
    assert '未区分' in str(list(legacy_book['分析与说明'].values))
    assert next(r for r in legacy_book['成员任务分析'].values if r[0]=='bob')[-3:]==(0,1,0)
    assert any('未区分' in p.text for p in Document(BytesIO(build_word(legacy))).paragraphs)
    assert legacy==before
    if not participated:
        with f() as db:
            actor=principal_for_user(db.get(User,'bob'))
            snapshot=ReportSnapshot(team_id='team',subject_user_id='bob',week_start=mine['week_start'],
                cutoff=done['accepted_at'],snapshot_key='proxy',created_by='bob',data=mine)
            db.add(snapshot)
            db.flush()
            brief,=history_rows(db,'team','bob','weekly')
            assert brief.data['recorded_tasks']==[{'id':t['id']}]
            for row in (brief,snapshot):
                access=ReportAccess(db,actor,[row.data])
                access.check_personal(row,{'project'})
                with pytest.raises(AppError,match='授权'):
                    access.check_personal(row,set())
            auth=export_authorization(db,actor,mine)
            assert set(auth['tasks'])=={t['id']}
            db.query(ProjectMember).filter_by(project_id='project',user_id='bob').delete()
            db.flush()
            with pytest.raises(AppError) as revoked:
                check_export_authorization(db,actor,dict(mine,_authorization=auth))
            assert revoked.value.code=='EXPORT_SCOPE_CHANGED'
            with pytest.raises(AppError):
                ReportAccess(db,actor,[brief.data]).check_personal(brief,{'project'})


def test_proxy_validation_and_handover(api_ctx):
    c,login,f,_=api_ctx
    login('admin')
    t=assigned(c)
    downgrade(c)
    login('bob')
    t=action(c,t,'start')
    assert post(c,t,'submit',summary='交接前',record_for=record).status_code==409
    login('admin')
    t=action(c,t,'reassign',assignee_id='bob',collaborator_ids=[],reason='接手归档')
    login('bob')
    for change in [dict(worker_id='admin'),dict(worker_id='bob'),dict(reason=' '),dict(source=''),dict(participated='false')]:
        assert post(c,t,'submit',summary='错误',record_for={**record,**change}).status_code==400
    sent=action(c,t,'submit',summary='现场由原主办完成',record_for=record)
    login('admin')
    d,=c.get(TASKS+'/'+t['id']+'/deliveries').json()
    done=action(c,sent,'accept',delivery_id=d['id'],attribution_confirmed=True)
    assert done['assignee_id']=='bob' and d['attribution']['worker_id']=='alice'
    data=reports(f,done)
    assert data['weekly_totals']['completed']==1
    assert sum(m['contribution_counts']['primary'] for m in data['member_analysis'])==1


def test_old_records_transfer_and_independent_evidence():
    t=dict(id='demo',status='accepted',accepted_at='2026-12-08',assignee_id='bob',collaborator_ids=[],
           deliveries=[dict(created_by='alice',created_at='2026-12-07',summary='代录只是旧文字')],
           events=[dict(actor_id='admin',action='accept',created_at='2026-12-08')])
    r=dict(week_start='2026-12-07',tasks=[t],by_member=[dict(user_id=u) for u in ('alice','bob','admin')])
    original=deepcopy(r)
    result=enrich_weekly_report(r)
    assert result['member_analysis'][0]['contribution_counts']['participant']==1
    assert result['member_analysis'][2]['weekly_totals']['completed']==0
    assert any('未区分' in s for s in result['explanations']) and r==original
    t['deliveries'][0]['attribution']=dict(record,worker_id='bob',mode='proxy')
    t['events'].append(dict(actor_id='alice',action='record_test',created_at='2026-12-08'))
    assert enrich_weekly_report(r)['member_analysis'][0]['contribution_counts']['participant']==1
    t['events'][-1]['created_at']='2026-12-04'
    assert enrich_weekly_report(r)['member_analysis'][0]['contribution_counts']['record_only']==1
    t.update(recorded_by_self=True,deliveries=[],events=[])
    assert enrich_weekly_report(r)['member_analysis'][1]['contribution_counts']['primary']==0


def test_attribution_migration(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/old.db')
    command.upgrade(cfg,'0045')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    def names():
        return {r['name'] for r in inspect(engine).get_columns('deliveries')}
    before=names()
    command.upgrade(cfg,'0046')
    assert names()==before|{'attribution'}
    with engine.begin() as db:
        db.exec_driver_sql("""INSERT INTO report_snapshots
          (id,snapshot_key,team_id,week_start,cutoff,data,created_by,created_at)
          VALUES ('a','one','team','2026-12-07','2026-12-09',
          '{"recorded_tasks":[{"id":"t","title":"private"}]}','u','2026-12-09')""")
        assert db.exec_driver_sql("SELECT json_extract(data,'$.recorded_tasks') FROM report_snapshot_refs").scalar()=='[{"id":"t"}]'
        db.exec_driver_sql("UPDATE report_snapshots SET data='{}' WHERE id='a'")
        assert db.exec_driver_sql("SELECT json_extract(data,'$.recorded_tasks') FROM report_snapshot_refs").scalar()=='[]'
    command.downgrade(cfg,'0045')
    assert names()==before
    engine.dispose()
