"""自然周和实际工作归属在预览、历史、订阅与导出中保持一致。"""
from copy import deepcopy
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
from sqlalchemy import select

from test_api import api_ctx
from test_stage_reports import _task
from task_center.core.security import principal_for_user
from task_center.extended import weekly_snapshot
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.report_delivery import report_email
from task_center.integrations.reporting import summary
from task_center.models import Delivery, TaskCollaborator, TaskEvent, TaskOwner, User

API = '/api/v1/reports/stage'
WEEK = dict(team_id='team', report_type='personal', cadence='weekly', date='2025-01-05')
IMPORTED = '原台账材料归档（不代表新流程交付或验收）'


def _work(db):
    def complete(ident, title, who='bob', stamp='2025-01-01'):
        return _task(ident, title, 'accepted', assignee_id=who, completed_at=stamp, acceptor_id='alice')

    db.add_all([
        complete('owned', '仅负责验收的事项'), complete('archive', '别人的导入事项'),
        complete('mine', '我独立开发', 'alice', '2024-12-29T16:00:00Z'),
        complete('co', '我协作完成', stamp='2025-01-05T15:59:59Z'),
        complete('early', '上周任务', 'alice', '2024-12-29T15:59:59Z'),
        complete('late', '下周任务', 'alice', '2025-01-05T16:00:00Z'),
        complete('handover', '转派前联调'), complete('delivery', '转派前交付'),
        complete('progress', '转派前研发'), complete('past', '仅上周参与'),
        _task('planned', '仅跟进的计划', assignee_id='bob', start_date='2025-01-08'),
        _task('pending', '等待本人验收', 'pending_review', assignee_id='bob', acceptor_id='alice'),
    ])
    db.flush()
    db.add_all([TaskOwner(task_id=i,user_id='alice') for i in ('owned','archive','planned','pending','past')])
    db.add_all([
        TaskCollaborator(task_id='co',user_id='alice'),
        TaskEvent(task_id='owned',actor_id='alice',action='accept',created_at='2025-01-01'),
        TaskEvent(task_id='archive',actor_id='alice',action='import.workbook',created_at='2025-01-01'),
        TaskEvent(task_id='progress',actor_id='alice',action='progress',created_at='2025-01-02'),
        TaskEvent(task_id='past',actor_id='alice',action='submit',created_at='2024-12-29T15:59:59Z'),
        TaskEvent(task_id='handover',actor_id='alice',action='progress',created_at='2025-01-05T10:00:00Z',
                  details={'note':'联调通过，已交接测试记录'}),
        Delivery(task_id='delivery',created_by='alice',version=1,created_at='2025-01-02',summary='交付原型'),
        Delivery(task_id='archive',created_by='alice',version=1,created_at='2025-01-01',summary=IMPORTED),
        Delivery(task_id='mine',created_by='alice',version=1,created_at='2025-01-01',summary=IMPORTED),
    ])
    db.commit()


def test_personal_statistics_keep_weekly_evidence_after_reassignment(api_ctx):
    _, _, factory, _ = api_ctx
    with factory() as db:
        _work(db)
        actor = principal_for_user(db.get(User, 'alice'))
        scope = dict(team_id='team', start='2024-12-30', end='2025-01-06',
                     personal_user_id='alice', personal_project_ids=['project'])
        full = summary(db, actor, scope)
        compact = summary(db, actor, scope, compact=True)
    ids = {task['id'] for task in compact['tasks']}
    assert {'progress', 'delivery', 'handover'} <= ids
    assert not ids.intersection({'owned', 'archive', 'past'})
    assert ids == {task['id'] for task in full['tasks']}
    assert compact['totals'] == full['totals']
    assert 'actual_minutes' not in compact['totals']
    assert all('events' not in task and 'deliveries' not in task for task in compact['tasks'])


def test_only_weekly_executors_natural_week_and_team_scope(api_ctx):
    client,login,factory,_=api_ctx
    with factory() as db:
        _work(db)
    login('alice')
    preview=client.get(API,params=WEEK).json()
    assert (preview['start'],preview['end']) == ('2024-12-30','2025-01-06')
    selected={'mine','co','handover','delivery','progress'}
    assert {t['id'] for t in preview['stage']['completed']}==selected
    assert not preview['stage']['next_plan'] and not preview['stage']['unfinished']
    assert 'actual_minutes' not in preview['stage']['totals']
    saved=client.post(API+'/generate',json=dict(WEEK,date='2024-12-30')).json()
    assert saved['stage']==preview['stage']
    params=dict(WEEK,snapshot_id=saved['snapshot_id'])
    document=Document(BytesIO(client.get(API+'/export',params=params).content))
    word=' '.join(p.text for p in document.paragraphs)
    workbook=load_workbook(BytesIO(client.get(API+'/export',params=dict(params,format='xlsx')).content))
    excel=' '.join(str(value) for sheet in workbook for row in sheet.values for value in row)
    with factory() as db:
        body=report_email(db.get(ReportSnapshot,saved['snapshot_id']))
        team=weekly_snapshot(db, principal_for_user(db.get(User,'admin')),'team',WEEK['date'])
    for text in (word,excel,body):
        assert '联调通过' in text
        assert '我独立开发' in text and '仅负责验收的事项' not in text and IMPORTED not in text
    me=next(m for m in team['member_analysis'] if m['user_id']=='alice')
    assert {t['id'] for t in me['task_details'] if t['completed_this_week']}==selected
    assert team['weekly_totals']['completed']==8
    login('admin')
    assert client.get(API,params=dict(WEEK,user_id='alice')).json()['stage']==preview['stage']
    team_stage=client.get(API,params=dict(WEEK,report_type='team')).json()['stage']
    assert team_stage['totals']['completed']==8 and IMPORTED not in str(team_stage)


def test_old_week_default_view_corrects_attribution_without_overwriting_pinned_version(api_ctx):
    client,login,factory,_=api_ctx
    with factory() as db:
        _work(db)
    login('alice')
    first=client.post(API+'/generate',json=WEEK).json()
    with factory() as db:
        old=db.get(ReportSnapshot,first['snapshot_id'])
        data=deepcopy(old.data)
        data.pop('execution_scope',None)
        data['tasks']=[dict(data['tasks'][0], id='owned', title='旧版负责事项', status='accepted',
                            completed_at='2025-01-02', assignee_id='bob', owner_ids=['alice'],
                            collaborator_ids=[],events=[],deliveries=[],worklogs=[])]
        old.data=data
        db.commit()
    pinned=client.get(API,params=dict(WEEK,snapshot_id=first['snapshot_id'])).json()
    assert '旧版负责事项' in str(pinned) and '历史' in pinned['stage']['note']
    corrected=client.get(API,params=WEEK).json()
    assert not corrected['snapshot'] and '旧版负责事项' not in str(corrected)
    assert corrected['stage']['totals']['completed']==5
    new=client.post(API+'/generate',json=WEEK).json()
    assert new['revision']==2 and new['supersedes_id']==first['snapshot_id']
    assert client.get(API,params=WEEK).json()['snapshot_id']==new['snapshot_id']
    with factory() as db:
        assert db.get(ReportSnapshot,first['snapshot_id']).data==data
        assert len(list(db.scalars(select(ReportSnapshot))))==2
