"""完成时间记录业务动作，不把任务跨度折算成工时。"""
import pytest
from sqlalchemy import select
from test_api import api_ctx, make_task
from task_center.models import DateEffort, Delivery, Task, Team, WorkLog


@pytest.mark.parametrize('value', ['20261220','2026-W52-1','2026-W01-1','2026-02-29','2026-13-01',False,0])
def test_due_date_requires_canonical_calendar_day(api_ctx, value):
    client, login, factory, _ = api_ctx
    login('admin')
    row = make_task(client)
    path = '/api/v1/tasks/' + row['id']
    response = client.patch(path, json={'expected_version':row['version'], 'due_date':value})
    assert response.status_code == 400 and response.json()['code'] == 'VALIDATION_ERROR'
    with factory() as db:
        assert db.get(Task, row['id']).version == row['version']


def test_non_date_edit_preserves_legacy_day_until_explicit_repair(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    row = make_task(client)
    path = '/api/v1/tasks/' + row['id']
    with factory() as db:
        db.get(Task, row['id']).due_date = '20261220'
        db.commit()
    edited = client.patch(path, json={'expected_version':row['version'], 'title':'新标题'}).json()
    assert edited['due_date'] == '20261220'
    assert client.post(path + '/publish', json={'expected_version':edited['version']}).status_code == 400
    for value in ['', None, '2028-02-29']:
        edited = client.patch(path, json={'expected_version':edited['version'], 'due_date':value}).json()
        assert edited['due_date'] == value
    assert client.post(path + '/publish', json={'expected_version':edited['version']}).status_code == 200


def test_task_actions_keep_dates_and_never_produce_effort(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    row = make_task(client)
    path = '/api/v1/tasks/' + row['id']

    def act(name, **extra):
        result = client.post(path + '/' + name, json=dict(expected_version=row['version'], **extra))
        assert result.status_code == 200, result.text
        return result.json()

    row = act('publish')
    login('alice')
    row = act('start')
    assert row['actual_start_at']
    assert 'worklog' not in row['allowed_actions']
    assert client.post(path + '/worklogs', json=dict(work_date='2026-03-21', minutes=10)).status_code >= 400
    assert client.get(path + '/worklogs').status_code in (404, 405)
    row = act('submit', summary='已核对')
    assert row['latest_delivery_at']
    login('admin')
    row = act('accept')
    assert row['completed_at'] and row['status'] == 'accepted'
    assert 'correct_effort_dates' not in row['allowed_actions']
    for item in [row, client.get(path).json(), *client.get('/api/v1/tasks').json()]:
        assert not {'estimated_minutes','actual_minutes','effort_entries','planned_minutes','worklogs'} & item.keys()
    assert 'worklog_ids' not in client.get(path+'/deliveries').json()[0]
    with factory() as db:
        assert db.get(DateEffort, row['id']) is None
        assert db.scalar(select(WorkLog.id)) is None
        assert not db.scalar(select(Delivery)).worklog_ids


def test_retired_worklogs_stay_in_storage_and_do_not_inflate_results(api_ctx):
    client, login, factory, _ = api_ctx
    login('admin')
    row = make_task(client)
    with factory() as db:
        task = db.get(Task, row['id'])
        task.status = 'in_progress'
        task.estimated_minutes = 480
        db.add(WorkLog(task_id=task.id, user_id='alice', work_date='2026-01-01', minutes=600, note='旧记录'))
        db.commit()
    login('alice')
    items = client.get('/api/v1/tasks?mine=true').json()
    assert [item['id'] for item in items] == [row['id']]
    assert not any(key.endswith('_minutes') or key.startswith('effort') for key in items[0])
    assert 'weekly_capacity' not in client.get('/api/v1/auth/me').json()
    with factory() as db:
        assert db.scalar(select(WorkLog.minutes)) == 600
        assert db.get(Task, row['id']).estimated_minutes == 480


def test_shared_project_team_filter_never_grants_access(api_ctx):
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.add(Team(id='sales', name='另一团队', manager_id='admin'))
        db.flush()
        for ident, project, assignee, status in [
            ('free','project',None,'todo'), ('assigned','project','bob','todo'),
            ('mine','project','alice','todo'), ('draft','project',None,'draft'),
            ('outside','secret',None,'todo'),
        ]:
            db.add(Task(id=ident, number=ident, title=ident, project_id=project, owner_team_id='sales',
                        created_by='admin', assignee_id=assignee, type='bug', status=status))
        db.commit()
    login('alice')
    visible = client.get('/api/v1/tasks?team_id=sales').json()
    assert {t['id'] for t in visible} == {'free','mine'}
    assert [t['id'] for t in client.get('/api/v1/tasks?team_id=sales&mine=true').json()] == ['mine']
    for ident in ['assigned','draft','outside']:
        assert client.get('/api/v1/tasks/' + ident).status_code == 404
    assert client.get('/api/v1/tasks?project_id=secret').json() == []

def test_old_report_can_be_read_and_exported_without_hours_or_changing_the_snapshot():
    import copy
    import json
    from io import BytesIO
    from docx import Document
    from openpyxl import load_workbook
    from task_center.integrations.reporting import enrich_weekly_report, build_excel, build_word
    from task_center.integrations.weekly_mail import render_weekly_email

    task = dict(id='t', number='D-1', title='补齐验收证据', type='bug', status='accepted',
                accepted_at='2026-12-17', assignee_id='a', assignee_name='成员甲',
                estimated_minutes=300, planned_minutes=400, actual_minutes=1234)
    entry = dict(id='w', task_id='t', user_id='a', work_date='2026-12-16', minutes=1234, note='历史私密内容')
    task['worklogs'] = [entry]
    raw = dict(week_start='2026-12-14', team_name='平台组', cutoff='2026-12-20',
               tasks=[task], worklogs=[entry], totals=dict(actual_minutes=1234),
               by_member=[], by_project=[], by_customer=[], filters={})
    original = copy.deepcopy(raw)
    report = enrich_weekly_report(raw)
    assert report['weekly_totals']['completed'] == 1
    assert raw == original
    assert not any(k.endswith('_minutes') or k == 'completion_efficiency' for k in report['weekly_totals'])
    workbook = load_workbook(BytesIO(build_excel(report)))
    excel = str(workbook.sheetnames)+str([list(sheet.values) for sheet in workbook])
    doc = Document(BytesIO(build_word(report)))
    word = str([p.text for p in doc.paragraphs]+[c.text for table in doc.tables for row in table.rows for c in row.cells])
    for result in [excel, word, str(render_weekly_email(raw)), json.dumps(report, ensure_ascii=False)]:
        assert '补齐验收证据' in result
        for removed in ['工时', '分钟', '效率', '计划分摊', '日期推算', '实际投入', '历史私密内容', '1234']:
            assert removed not in result


def test_monthly_report_omits_retired_metrics_from_saved_sections():
    from copy import deepcopy
    from task_center.integrations.reporting import task_report_view
    task = dict(id='t', title='核对合同', actual_minutes=25, planned_minutes=30)
    stage = dict(completed=[], unfinished=[task], next_plan=[task], totals=dict(unfinished=1, actual_minutes=25),
                 sections={'unfinished':[dict(task_ids=['t'], points=['已对照客户条款'])]})
    raw = dict(cadence='monthly', stage=stage, tasks=[dict(id='t', project_id='p')])
    original = deepcopy(raw)
    public = task_report_view(raw)
    assert 'minutes' not in str(public)
    assert public['stage']['totals']=={'unfinished':1}
    assert public['stage']['unfinished'][0]['title']=='核对合同'
    assert public['stage']['sections']==stage['sections'] and raw==original
