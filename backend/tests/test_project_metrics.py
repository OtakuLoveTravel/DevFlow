"""面向管理者的项目分析口径与可追溯样本。"""
from datetime import UTC, date, datetime as RealDateTime

from task_center.execution_records import StepEvent
from task_center.execution_status import session_aliases
from task_center.integrations import project_risks
from task_center.models import Task, TaskEvent
from test_feature04 import ctx, ext_ctx, f

DAY = date(2026, 12, 12)


def report(ctx, day=DAY):
    db, admin, _ = ctx
    db.commit()
    return project_risks.risks(db, admin, 'project', day)


def event(db, action, at):
    db.add(TaskEvent(task_id='t', actor_id='admin', action=action, created_at=at))


def test_completed_wait_multiple_reviews_count_once_and_open_clock_separate(ctx):
    db, *_ = ctx
    task = db.get(Task, 't')
    task.status = 'accepted'
    task.accepted_at = '2026-12-11T03:00:00Z'
    for action, at in [('publish','2026-12-09T03:00:00Z'),
                       ('submit','2026-12-10T01:00:00Z'), ('reject','2026-12-10T03:00:00Z'),
                       ('submit','2026-12-10T15:00:00Z'), ('accept',task.accepted_at)]:
        event(db, action, at)
    final = report(ctx)['metrics']
    assert final['cycle_hours']['value'] == 48
    assert final['reviewed_hours']['hours'] == {'t':14}
    assert final['waiting_hours']['value'] is None
    assert final['first_pass']['value'] == 0 and final['first_pass']['total'] == 1
    assert final['rework']['value'] == 100 and final['rework']['total'] == 1
    before = report(ctx, date(2026, 12, 10))['metrics']
    assert before['reviewed_hours']['value'] == 2
    assert before['waiting_hours']['value'] == 1
    assert before['on_time']['value'] == 0


def test_no_early_deadline_penalty_or_fictitious_future_data(ctx, monkeypatch):
    class Clock(RealDateTime):
        @classmethod
        def now(cls, tz=None):
            return RealDateTime(2026, 12, 12, 15, 59, tzinfo=UTC)
    monkeypatch.setattr(project_risks, 'datetime', Clock)
    task = ctx[0].get(Task, 't')
    task.created_at = '2026-12-10T17:00:00Z'
    task.due_date = str(DAY)
    result = report(ctx)
    assert result['start'] == '2026-12-11'
    assert result['day_planned'] == ['t']
    assert result['metrics']['on_time']['value'] is None
    assert report(ctx, date(2026, 12, 15))['metrics']['on_time']['total'] == 0
    task.due_date = '2026-12-11'
    assert report(ctx)['metrics']['on_time']['value'] == 0
    task.due_date = None
    assert report(ctx)['metrics']['on_time']['total'] == 0


def test_reported_attempt_counts_preserve_primary_result_and_case_sources(ctx):
    db, _, actor = ctx
    for i, (attempt, alias, kind) in enumerate([
        ('a',0,'running'), ('a',0,'failed'), ('a',1,'succeeded'),
        ('b',0,'succeeded'), ('b',1,'succeeded'), ('c',0,'failed')
    ]):
        db.add(StepEvent(task_id='t', user_id='alice', credential_id='agent', request_id=str(i),
            attempt_id=attempt, step_id='test', session_alias=session_aliases(attempt)[alias],
            kind=kind, summary='private', occurred_at=f'2026-12-10T0{i}:00:00Z'))
    for i, (kind, ref) in enumerate([
        ('intervention','a'), ('intervention','a'), ('intervention','unrelated'), ('case','A'), ('case','B')
    ]):
        f.record(f.ActivityInput(event_id='e'+str(i), task_id='t', kind=kind, evidence_ref=ref,
                 occurred_at=f'2026-12-10T0{i}:00:00Z'), 'project', actor, db)
    metrics = report(ctx)['metrics']
    for key in ('ai_completed', 'intervention'):
        metric = metrics[key]
        assert metric['value'] == 33.3
        assert metric['batches'] == {'t': {'n':1,'total':3}}
        assert 'private' not in str(metric)
    assert metrics['case_reuse']['total'] == metrics['case_reuse']['n'] == 1
    assert report(ctx, date(2026, 12, 9))['metrics']['ai_completed']['value'] is None


def test_knowledge_citation_and_activity_deduplicate_under_current_access(ctx):
    from task_center.feature06 import invoke
    from task_center.integrations.reporting import SHANGHAI
    db, admin, alice = ctx
    today = RealDateTime.now(SHANGHAI).date()
    source = Task(id='ref', title='参考案例', number='TC-Case', project_id='project',
                  owner_team_id='team', assignee_id='alice', created_by='admin', status='accepted')
    db.add(source)
    db.commit()
    draft = invoke(db, alice, 'save_knowledge_draft', dict(
        project_id='project', source_id='ref', source_version=1, request_id='report-case',
        symptom='乱码', cause='编码', solution='UTF-8', verification='回读', caution='备份', applies='V1'))
    published = invoke(db, admin, 'review_knowledge', dict(
        project_id='project', entry_id=draft['id'], decision='publish', request_id='publish-case'))
    invoke(db, alice, 'knowledge_feedback', dict(
        project_id='project', entry_id=published['id'], action='cite', task_id='t', request_id='cite-case'))
    result = report(ctx, today)['metrics']['case_reuse']
    assert result['n'] == 1 and result['total'] == 2 and result['matched'] == ['t']
    source.version += 1
    assert report(ctx, today)['metrics']['case_reuse']['n'] == 0
    source.version -= 1
    db.commit()
    f.record(f.ActivityInput(event_id='e1', task_id='t', kind='case', evidence_ref='A',
             occurred_at=RealDateTime.now(UTC)), 'project', alice, db)
    assert report(ctx, today)['metrics']['case_reuse']['n'] == 1


def test_sources_exclude_paused_tasks_and_respect_member_scope(ctx):
    db, admin, alice = ctx
    for key, state in [('paused', 'paused'), ('other', 'in_progress')]:
        db.add(Task(id=key, title='不应展示', number=key, project_id='project', owner_team_id='team',
                    assignee_id='bob', created_by='admin', status=state,
                    due_date='2026-12-10', created_at='2026-12-01T00:00:00Z'))
        db.flush()
        db.add(StepEvent(task_id=key, user_id='bob', credential_id='bot', request_id=key,
            attempt_id=key, step_id='test', session_alias='old', kind='succeeded', summary='private',
            occurred_at='2026-12-10T02:00:00Z'))
    result = report(ctx)
    assert result['metrics']['ai_completed']['batches'] == {'other': {'n':1, 'total':1}}
    member = project_risks.risks(db, alice, 'project', DAY)
    assert member['metrics']['ai_completed']['value'] is None
    assert member['metrics']['ai_completed']['batches'] == {}
    assert member['metrics']['on_time']['sources'] == ['t']
    assert 'other' not in str(member['metrics'])
