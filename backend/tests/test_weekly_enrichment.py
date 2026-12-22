"""周报内容、确定性分析和不可变快照补充字段。"""
from copy import deepcopy
from io import BytesIO
import pytest
from openpyxl import load_workbook
from docx import Document


def sample():
    tasks=[
        {'id':'old','number':'T-1','title':'历史完成不重复','status':'accepted','completed_at':'2026-10-01','created_at':'2026-12-11','estimated_minutes':999,'assignee_id':'alice'},
        {'id':'done','number':'T-2','title':'本周完成','status':'accepted','completed_at':'2026-12-11T00:00:00+00:00','estimated_minutes':120,'assignee_id':'alice'},
        {'id':'carry','number':'T-3','title':'结转阻塞','status':'todo','created_at':'2026-11-01','due_date':'2026-12-09','blocked_reason':'依赖未就绪','estimated_minutes':60,'assignee_id':None},
        {'id':'future','number':'T-4','title':'未来新增不回写历史','status':'todo','created_at':'2026-12-21','start_date':'2026-12-21','estimated_minutes':90,'assignee_id':'alice'},
    ]
    return {'tasks':tasks,'week_start':'2026-12-07','cutoff':'2026-12-11T10:00:00+00:00','by_member':[{'user_id':'alice','name':'甲'}], 'worklogs':[{'id':'w','task_id':'done','user_id':'alice','user_name':'甲','work_date':'2026-12-11','minutes':60,'note':'本人工作记录'}],'totals':{}}


def test_weekly_scope_metrics_and_factual_rules_do_not_mutate_input():
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample();original=deepcopy(report)
    result=enrich_weekly_report(report)
    assert report==original
    assert {t['id'] for t in result['task_details']}=={'done','carry'}
    totals=result['weekly_totals']
    assert (totals['total'],totals['completed'],totals['completion_rate'])==(2,1,50)
    assert not {'planned_minutes','actual_minutes','completion_efficiency'}.intersection(totals)
    assert 'worklogs' not in result and all('estimated_minutes' not in t for t in result['tasks'])
    assert totals['blocked']==1 and totals['unassigned']==1 and totals['overdue']==1
    assert {'blocked','overdue','unassigned'} <= {row['code'] for row in result['analysis']}
    assert result['improvements'] and any('团队只计一次' in text for text in result['explanations'])
    assert result['member_analysis'][0]['weekly_totals']['total']==1


def test_personal_report_without_time_entries_has_no_efficiency_warnings():
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample();report.update(report_type='personal',subject_user_id='alice',subject_user_name='甲');report['worklogs']=[]
    result=enrich_weekly_report(report)
    assert not {'completion_efficiency','missing_worklogs'}.intersection(result['weekly_totals'])
    assert [m['user_id'] for m in result['member_analysis']]==['alice']
    assert all('投入' not in row['description'] for row in result['analysis'])
    assert result['narrative'] and all(isinstance(text,str) for text in result['narrative'])


def test_renderers_include_weekly_metrics_member_analysis_and_actions():
    from task_center.integrations.reporting import enrich_weekly_report, build_excel, build_word
    report=enrich_weekly_report(sample())
    wb=load_workbook(BytesIO(build_excel(report)))
    assert {'周报完成情况','周报任务明细','成员任务分析','分析与说明','提升措施'} <= set(wb.sheetnames)
    assert '历史完成不重复' not in str(list(wb['任务明细'].values))
    doc=Document(BytesIO(build_word(report)));text='\n'.join(p.text for p in doc.paragraphs)
    assert all(title in text for title in ['周报完成情况','成员任务情况分析','分析与说明','提升措施'])
    assert '历史完成不重复' not in text


@pytest.mark.parametrize('completion,expected',[
    ('2026-12-06T16:00:00+00:00',True),
    ('2026-12-06T15:59:59+00:00',False),
    ('2026-12-13T15:59:59+00:00',True),
    ('2026-12-13T16:00:00+00:00',False),
    (None,False),
])
def test_completion_evidence_uses_beijing_week_boundary(completion,expected):
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample();report['tasks']=[dict(report['tasks'][1],completed_at=completion,created_at='2026-12-08',due_date='2026-12-11')];report['worklogs']=[]
    result=enrich_weekly_report(report)
    assert result['weekly_totals']['completed']==int(expected)
    assert result['task_details'][0]['completed_this_week'] is expected


def test_member_analysis_does_not_copy_other_private_worklog_notes():
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample();report['tasks'][1].update(owner_ids=['bob'],owner_names=['乙'],worklogs=[{'user_id':'alice','note':'甲的隐私'},{'user_id':'bob','note':'乙的隐私'}])
    result=enrich_weekly_report(report)
    alice=next(m for m in result['member_analysis'] if m['user_id']=='alice')
    bob=next(m for m in result['member_analysis'] if m['user_id']=='bob')
    assert '乙的隐私' not in str(alice)
    assert '甲的隐私' not in str(bob)


def test_cached_personal_snapshot_is_enriched_without_persistent_rewrite(ext_ctx):
    from task_center.integrations.personal_reporting import personal_snapshot
    from task_center.integrations.records import ReportSnapshot
    from task_center.core.security import principal_for_user
    from task_center.models import Task
    from test_extended import ext_draft
    from sqlalchemy import select
    db,admin,alice,_,_,_=ext_ctx
    task=ext_draft(db,admin);row=db.get(Task,task['id']);row.status='accepted';row.completed_at='2026-12-11';db.commit()
    first=personal_snapshot(db,principal_for_user(alice),'team','alice','2026-12-07',True)
    snapshot=db.scalar(select(ReportSnapshot));stored=deepcopy(snapshot.data)
    assert 'weekly_totals' not in stored
    row.estimated_minutes=999;db.commit()
    again=personal_snapshot(db,principal_for_user(alice),'team','alice','2026-12-07')
    assert again['weekly_totals']==first['weekly_totals']
    assert snapshot.data==stored


from test_extended import ext_ctx


def test_narrative_extracts_bracket_short_title_and_retains_full_task_text():
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample()
    title='【开发任务｜病历首页导出】\n任务说明：'+'需要实现复杂导出功能。'*20+'\n验收标准：逐行核对全部数据。'
    report['tasks'][1]['title']=title
    result=enrich_weekly_report(report)
    assert '“病历首页导出”' in result['narrative'][0]
    assert '验收标准' not in result['narrative'][0] and len(result['narrative'][0])<100
    assert next(task for task in result['task_details'] if task['id']=='done')['title']==title
    assert report['tasks'][1]['title']==title


def test_narrative_cleans_number_and_label_then_shortens_only_first_sentence():
    from task_center.integrations.reporting import enrich_weekly_report
    report=sample()
    title='12、任务说明：'+'核对患者档案重复字段并完成数据修复'*5+'。验收标准：所有记录一致。'
    report['tasks'][1]['title']=title
    result=enrich_weekly_report(report)
    first=result['narrative'][0]
    assert '12、' not in first and '任务说明：' not in first and '验收标准' not in first
    assert '…' in first and len(first)<100
    assert result['task_details'][0]['title']==title
    assert any('共有 2 项任务' in paragraph for paragraph in result['narrative'])

def test_legacy_weekly_authorization_ignores_unused_fingerprint_metadata(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.integrations.records import ReportSnapshot
    from task_center.core.security import principal_for_user
    from task_center.models import File
    from test_extended import ext_draft
    from sqlalchemy import select
    db,admin,*_=ext_ctx;actor=principal_for_user(admin);task=ext_draft(db,admin)
    db.add(File(id='captured-source',task_id=task['id'],kind='source',filename='证据.docx',storage_key='captured-source',size=1,sha256='x',shared=False,created_by=admin.id,ready=True));db.commit()
    first=weekly_snapshot(db,actor,'team','2026-12-07',[],True)
    stored=db.get(ReportSnapshot,first['snapshot_id']);data=deepcopy(stored.data)
    data['_authorization']['tasks']['legacy-unused-index']={'manages':False}
    data['_authorization']['files']['legacy-unused-file']=False
    stored.data=data;db.commit();before=deepcopy(stored.data)
    result=weekly_snapshot(db,actor,'team','2026-12-07')
    assert result['snapshot_id']==first['snapshot_id'] and stored.data==before


def test_weekly_scope_error_has_safe_diagnostic_reason(ext_ctx):
    import pytest
    from task_center.extended import weekly_snapshot
    from task_center.models import File,ProjectMember,TeamMember
    from task_center.core.security import principal_for_user
    from task_center.core.errors import AppError
    from test_extended import ext_draft
    from sqlalchemy import select
    db,admin,*_=ext_ctx;admin.role='manager';db.commit();actor=principal_for_user(admin);task=ext_draft(db,admin)
    db.add(File(id='revoked-secret',task_id=task['id'],kind='source',filename='private-secret.docx',storage_key='private-secret',size=1,sha256='private-hash',shared=False,created_by=admin.id,ready=True));db.commit()
    weekly_snapshot(db,actor,'team','2026-12-07',[],True)
    db.scalar(select(ProjectMember).where(ProjectMember.user_id==admin.id)).role='member';db.scalar(select(TeamMember).where(TeamMember.user_id==admin.id)).role='member';db.commit()
    with pytest.raises(AppError) as error:weekly_snapshot(db,actor,'team','2026-12-07')
    assert error.value.code=='SNAPSHOT_SCOPE_CHANGED'
    assert error.value.details and error.value.details['reason_code']=='SNAPSHOT_SCOPE_INCOMPLETE'
    assert 'private-secret' not in str(error.value.details)

def test_shared_weekly_v1_v2_readable_by_other_explicit_manager_with_exports(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.models import File,ProjectMember,TeamMember
    from task_center.integrations.reporting import build_excel,build_word
    from task_center.core.security import principal_for_user
    from test_extended import ext_draft
    from sqlalchemy import select
    db,admin,alice,bob,*_=ext_ctx;task=ext_draft(db,admin)
    db.add(File(id='shared-team-source',task_id=task['id'],kind='source',filename='来源.docx',storage_key='team-source',size=1,sha256='x',shared=False,created_by=admin.id,ready=True))
    bob.role='manager';db.scalar(select(ProjectMember).where(ProjectMember.user_id==bob.id)).role='manager';db.scalar(select(TeamMember).where(TeamMember.user_id==bob.id)).role='manager';db.commit()
    first=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True)
    second=weekly_snapshot(db,principal_for_user(admin),'team','2026-12-07',[],True,recalculate=True)
    for original in (first,second):
        report=weekly_snapshot(db,principal_for_user(bob),'team','2026-12-07',snapshot_id=original['snapshot_id'])
        assert report['snapshot_id']==original['snapshot_id']
        assert build_excel(report).startswith(b'PK') and build_word(report).startswith(b'PK')

def test_new_team_project_does_not_revoke_access_to_historical_captured_scope(ext_ctx):
    from task_center.extended import weekly_snapshot
    from task_center.models import Project,ProjectTeam
    from task_center.core.security import principal_for_user
    from test_extended import ext_draft
    db,admin,*_=ext_ctx;admin.role='manager';db.commit();actor=principal_for_user(admin);ext_draft(db,admin)
    first=weekly_snapshot(db,actor,'team','2026-12-07',[],True)
    db.add(Project(id='new-unrelated-project',name='后来新增的项目'));db.flush();db.add(ProjectTeam(project_id='new-unrelated-project',team_id='team'));db.commit()
    assert weekly_snapshot(db,actor,'team','2026-12-07')['snapshot_id']==first['snapshot_id']
