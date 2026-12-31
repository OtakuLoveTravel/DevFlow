"""统一预览、固定快照、Word 正文与 Excel 明细使用同一批合成事实。"""
from copy import deepcopy
from io import BytesIO

from docx import Document
from openpyxl import load_workbook
import pytest
from sqlalchemy import select

from test_api import api_ctx
from test_extended import ext_ctx, ext_draft
from task_center.integrations.records import Notification, ReportSnapshot
from task_center.integrations.stage_content import compose_stage
from task_center.core.security import principal_for_user
from task_center.integrations.stage_reporting import period_bounds, render_stage_email, stage_report
from task_center.models import (Delivery, ProjectMember, ProjectTeam, Task, TaskEvent, TeamMember,
                                User, WorkLog)
from task_center.services import TaskService

API = '/api/v1/reports/stage'
PARAMS = dict(team_id='team', date='2024-12-31', cadence='monthly')


def _task(ident, title, status='todo', **values):
    return Task(**{**dict(id=ident, number='T-' + ident, title=title, status=status, created_by='admin',
                         assignee_id='alice', project_id='project', owner_team_id='team',
                         created_at='2024-12-03T04:00:00Z'), **values})


def test_stage_only_self_recorded_and_legacy_completion_are_not_inferred_from_status():
    task = dict(id='one', title='归档', status='accepted', completed_at='2025-01-05')
    report = dict(tasks=[task], start='2024-12-30', end='2025-01-06', next_end='2025-01-13')
    legacy = compose_stage(report)
    assert 'recorded_by_self' not in legacy['completed'][0]
    assert '本人补录' not in str(legacy) and '已验收' not in str(legacy)
    task.update(recorded_by_self=True, created_at='2025-01-06')
    recorded = compose_stage(report)
    assert recorded['totals'] == legacy['totals']
    assert '未经评审' in recorded['completed'][0]['summary']
    assert '其中本人补录 1 项' in recorded['sections']['completed'][0]['points'][0]
    assert compose_stage(dict(report, start='2025-01-06',end='2025-01-13'))['totals']['total'] == 0


def _fixtures(factory):
    with factory() as db:
        db.add_all([
            _task('done', '订单导出', 'accepted', accepted_at='2024-12-31T15:59:59Z', completed_at='2024-11-20'),
            _task('late', '下期完成', 'accepted', accepted_at='2025-01-05T16:00:00Z'),
            _task('old', '历史导入', 'accepted', completed_at='2024-10-01'),
            _task('blocked', '退款审核', 'in_progress', progress=65, blocked_reason='等待接口字段确认'),
            _task('missing', '=1+2', 'in_progress', progress=20),
            _task('review', '结算凭证', 'pending_review', progress=100),
            _task('paused', '已暂停事项', 'paused', blocked_reason='暂停原因'),
            _task('cancelled', '已终止事项', 'cancelled'),
            _task('draft', '草稿事项', 'draft'),
            _task('next', '账单对账', start_date='2025-01-06', due_date='2025-01-07'),
            _task('beyond', '两期后工作', start_date='2025-02-01'),
            _task('other', '其他成员的任务', 'in_progress', assignee_id='bob', progress=31),
        ])
        db.flush()
        db.add_all([
            Delivery(task_id='done', summary='补充按月筛选，已核对导出数据。仅供留档的第二段。', created_by='alice',
                     version=1, created_at='2024-12-31T02:00:00Z'),
            Delivery(task_id='done', summary='下期交付不得混入', created_by='alice',
                     version=2, created_at='2025-01-08T02:00:00Z'),
            TaskEvent(task_id='blocked', actor_id='alice', action='progress', created_at='2024-12-30',
                      details={'note': '已接入退款申请表', 'private': '不应出现在正文中'}),
            WorkLog(task_id='blocked', user_id='alice', work_date='2024-12-31', minutes=30, note='本人工作记录'),
            WorkLog(task_id='blocked', user_id='bob', work_date='2024-12-31', minutes=15, note='同事填报记录'),
        ])
        db.commit()


@pytest.mark.parametrize('cadence,day,bounds', [
    ('weekly', '2025-01-01', ('2024-12-30', '2025-01-06', '2025-01-13')),
    ('monthly', '2024-02-29', ('2024-02-01', '2024-03-01', '2024-04-01')),
    ('monthly', '2024-12-31', ('2024-12-01', '2025-01-01', '2025-02-01')),
    ('monthly', '2025-01-31', ('2025-01-01', '2025-02-01', '2025-03-01')),
])
def test_business_periods(cadence, day, bounds):
    assert period_bounds(cadence, day) == bounds


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_project_narrative_frozen_personal_and_team(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    _fixtures(factory)
    personal = dict(PARAMS, cadence=cadence)
    team = dict(personal, report_type='team')
    login('alice')
    assert client.get(API, params=team).status_code == 403
    assert client.get(API, params=dict(personal, user_id='bob')).status_code == 403
    assert client.get(API + '/export', params=personal).status_code == 404
    response = client.get(API, params=personal)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['can_generate'] and not data['snapshot'] and not data['can_export']
    assert data['start'] == ('2024-12-30' if cadence == 'weekly' else '2024-12-01')
    stage = data['stage']
    assert stage['totals'] == dict(total=4, completed=1, unfinished=3, progress=25, blocked=1,
                                   carryover=3, scheduled=1)
    assert [t['id'] for t in stage['completed']] == ['done']
    assert stage['completed'][0]['progress'] == 100
    assert {t['id']: t['plan_kind'] for t in stage['next_plan']} == {
        'blocked': 'carryover', 'review': 'carryover', 'missing': 'carryover', 'next': 'scheduled'}
    pending = {item['id']: item for item in stage['unfinished']}
    assert pending['review']['progress'] == 100 and '等待验收' in pending['review']['reason']
    assert pending['missing']['reason'] == '未记录未完成原因'
    assert pending['blocked']['reason'] == '等待接口字段确认' and '已接入退款申请表' in pending['blocked']['summary']
    assert '订单导出' in stage['summary'] and '等待接口字段确认' in stage['summary']
    assert '补充按月筛选' in stage['sections']['completed'][0]['points'][0]
    for hidden in ('其他成员的任务', '同事填报记录', '下期交付不得混入', '不应出现在正文中',
                   '已暂停事项', '已终止事项', '草稿事项', '两期后工作', '历史导入', '下期完成', '第二段'):
        assert hidden not in str(data)
    result = client.post(API + '/generate', json=personal)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved['snapshot'] and saved['can_export'] and saved['stage'] == stage
    assert all(not key.startswith('_') for key in saved) and 'tasks' not in saved
    login('admin')
    combined = client.post(API + '/generate', json=team).json()
    assert 'actual_minutes' not in combined['stage']['totals'] and '其他成员的任务' in str(combined)
    assert client.get(API, params=dict(team, snapshot_id=saved['snapshot_id'])).status_code == 404
    assert combined['snapshot_id'] != saved['snapshot_id']
    with factory() as db:
        db.get(Task, 'done').title = '生成报告后变更'
        assert not db.scalar(select(Notification))
        snapshot = db.get(ReportSnapshot, saved['snapshot_id'])
        before = deepcopy(snapshot.data)
        body = render_stage_email(snapshot.data)
        assert before == snapshot.data
        assert '等待接口字段确认' in body and '订单导出' in body and '补充按月筛选' in body
        assert '下期交付不得混入' not in body and '生成报告后变更' not in body
        db.commit()
    login('alice')
    assert client.post(API + '/generate', json=personal).json() == saved
    assert client.get(API, params=dict(personal, snapshot_id=saved['snapshot_id'])).json() == saved
    assert client.get(API, params=dict(personal, snapshot_id=combined['snapshot_id'])).status_code == 404
    assert client.get(API + '/history', params=personal).json()[0]['snapshot_id'] == saved['snapshot_id']
    other = dict(personal, cadence='monthly' if cadence == 'weekly' else 'weekly')
    assert client.get(API + '/history', params=other).json() == []
    assert client.get(API, params=dict(other, snapshot_id=saved['snapshot_id'])).status_code == 404
    assert client.get(API, params=dict(personal, date='2025-02-01', snapshot_id=saved['snapshot_id'])).status_code == 404
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id='alice')))
        db.commit()
    assert client.get(API + '/history', params=personal).json() == []
    for suffix in ('', '/export'):
        denied = client.get(API + suffix, params=dict(personal, snapshot_id=saved['snapshot_id']))
        assert denied.status_code == 403 and denied.json()['message'] == '个人报告的项目授权已变化'


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_native_word_and_formula_safe_excel_match_selected_snapshot(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    _fixtures(factory)
    login('alice')
    params = dict(PARAMS, cadence=cadence)
    if cadence == 'weekly':
        report = client.post('/api/v1/reports/personal/generate',
                             json={'team_id': 'team', 'week_start': params['date']}).json()
        params['snapshot_id'] = report['snapshot_id']
        report = client.get(API, params=params).json()
    else:
        report = client.post(API + '/generate', json=params).json()
        params['snapshot_id'] = report['snapshot_id']
    with factory() as db:
        db.get(Task, 'blocked').title = '后来修改的标题'
        db.commit()
    word = client.get(API + '/export', params=params)
    assert word.status_code == 200 and 'wordprocessingml' in word.headers['content-type']
    document = Document(BytesIO(word.content))
    sections = ['本周完成工作', '未完成工作与原因', '下周工作计划'] if cadence == 'weekly' else [
        '本月完成工作', '未完成工作与原因', '下月工作计划']
    assert [p.text for p in document.paragraphs if p.style.name == 'Heading 1'] == sections
    assert any(p.style.name == 'List Bullet' and '补充按月筛选' in p.text for p in document.paragraphs)
    assert any(p.style.name == 'List Number' and p.runs[0].bold and '账单对账' in p.text for p in document.paragraphs)
    content = '\n'.join(p.text for p in document.paragraphs)
    assert report['stage']['summary'] in content and '65%' in content and '后来修改的标题' not in content
    excel = client.get(API + '/export', params=dict(params, format='xlsx'))
    workbook = load_workbook(BytesIO(excel.content))
    assert workbook.sheetnames == ['报告摘要', *sections]
    assert workbook.active['B3'].value == report['stage']['summary']
    assert any(row[2] == '=1+2' and row[6] == '未记录未完成原因' for row in workbook[sections[1]].values)
    assert all(cell.data_type != 'f' for tab in workbook for row in tab for cell in row)
    assert client.get(API + '/export', params=dict(params, format='pdf')).status_code == 400


def test_invalid_period_and_empty_report(api_ctx):
    client, login, _, _ = api_ctx
    login('alice')
    empty = client.get(API, params=PARAMS).json()['stage']
    assert '暂无' in empty['summary'] and not any(empty['sections'].values())
    for changes in ({'date': '2025-02-29'}, {'date': '20261231'}, {'date': '9999-12-01'}, {'date': 42},
                    {'cadence': 'daily'}, {'report_type': 'org'}, {'report_type': 'team', 'user_id': 'alice'},
                    {'user_id': []}, {'team_id': []}):
        assert client.post(API + '/generate', json={**PARAMS, **changes}).status_code == 400


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_partial_projects_and_revoked_team_scope(api_ctx, cadence):
    client, login, factory, _ = api_ctx
    with factory() as db:
        db.get(User, 'bob').role = 'manager'
        db.scalar(select(TeamMember).filter_by(user_id='bob')).role = 'manager'
        db.add(ProjectTeam(project_id='secret', team_id='team'))
        db.add(ProjectMember(user_id='alice', project_id='secret'))
        db.add_all([_task('visible', '项目一'), _task('secret', '限定项目任务', project_id='secret')])
        db.commit()
    team = dict(PARAMS, report_type='team', cadence=cadence)
    login('bob')
    partial = client.get(API, params=team).json()
    assert not partial['can_generate'] and not partial['snapshot'] and not partial['can_export']
    assert partial['stage']['totals']['total'] == 1 and '限定项目任务' not in str(partial)
    denied = client.post(API + '/generate', json=team)
    assert denied.status_code == 403 and '团队报告' in denied.json()['message']
    personal = dict(PARAMS, user_id='alice', cadence=cadence)
    restricted = client.post(API + '/generate', json=personal).json()
    assert '限定项目任务' not in str(restricted)
    login('alice')
    own = client.post(API + '/generate', json=personal).json()
    assert '限定项目任务' in str(own) and own['snapshot_id'] != restricted['snapshot_id']
    login('admin')
    full = client.post(API + '/generate', json=team).json()
    assert '限定项目任务' in str(full)
    login('bob')
    assert client.get(API + '/history', params=team).json() == []
    for path in ('', '/export'):
        denied = client.get(API + path, params=dict(team, snapshot_id=full['snapshot_id']))
        assert denied.status_code in (403, 404) and '限定项目任务' not in denied.text
    with factory() as db:
        db.get(Task, 'visible').title = '本人授权内更新'
        db.commit()
    live = client.get(API, params=team)
    assert live.status_code == 200, live.text
    assert not live.json()['snapshot'] and not live.json()['can_generate'] and not live.json()['can_export']
    assert '本人授权内更新' in live.text and '限定项目任务' not in live.text
    assert client.get(API + '/export', params=team).status_code == 404
    assert client.get(API, params=dict(personal, snapshot_id=own['snapshot_id'])).status_code == 403


def test_cutoff_duplicate_records_and_progress_without_evidence():
    report = dict(start='2024-12-01', end='2025-01-01', next_end='2025-02-01', cadence='monthly',
                  cutoff='2024-12-05T12:00:00Z', tasks=[
                      dict(id='done', title='批量对账', status='accepted', completed_at='2024-12-05T10:00:00Z',
                           deliveries=[dict(created_at='2024-12-05T11:00:00Z', summary='新增批量核对'),
                                       dict(created_at='2024-12-05T13:00:00Z', summary='截止后记录')]),
                      dict(id='open', title='对账单导入', status='in_progress', created_at='2024-12-01'),
                      dict(id='paused', project_status='paused', title='暂停内容', status='todo', created_at='2024-12-01'),
                  ])
    old = deepcopy(report)
    result = compose_stage(report)
    assert old == report and '截止后记录' not in str(result) and '暂停内容' not in str(result)
    assert result['unfinished'][0]['progress'] is None
    assert '新增批量核对' in result['sections']['completed'][0]['points'][0]


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
@pytest.mark.parametrize('kind,user_id', [('personal', 'alice'), ('team', 'admin')])
def test_unchanged_scheduled_content_reuses_version_and_changed_report_preserves_history(api_ctx, cadence, kind, user_id):
    client, login, factory, _ = api_ctx
    _fixtures(factory)
    params = dict(PARAMS, report_type=kind, cadence=cadence)
    login(user_id)
    original = client.post(API + '/generate', json=params).json()
    with factory() as db:
        actor = principal_for_user(db.get(User, user_id))
        same = stage_report(db, actor, **params, generate=True, refresh=True)
        assert same['snapshot_id'] == original['snapshot_id']
        db.get(Task, 'blocked').progress = 82
        db.commit()
        latest = stage_report(db, actor, **params, generate=True, refresh=True)
        assert latest['revision'] == 2 and latest['supersedes_id'] == original['snapshot_id']
        assert '订阅到期' in latest['recalculation_reason']
        assert stage_report(db, actor, **params, generate=True, refresh=True)['snapshot_id'] == latest['snapshot_id']
        assert not db.scalar(select(Notification))
    assert client.get(API, params=params).json()['snapshot_id'] == latest['snapshot_id']
    old = client.get(API + '/export', params=dict(params, snapshot_id=original['snapshot_id']))
    current = client.get(API + '/export', params=dict(params, snapshot_id=latest['snapshot_id']))
    assert '65%' in str([p.text for p in Document(BytesIO(old.content)).paragraphs])
    assert '82%' in str([p.text for p in Document(BytesIO(current.content)).paragraphs])


def test_weekly_email_and_project_summary_use_the_same_period_and_actions():
    report = dict(week_start='2024-12-02', team_name='演示团队', cutoff='2024-12-08T12:00:00Z',
                  tasks=[
                      dict(id='a', title='修复订单排序', status='accepted', completed_at='2024-12-03',
                           project_id='a', project_name='结算服务'),
                      dict(id='b', title='补充客户资料', status='accepted', completed_at='2024-12-05',
                           project_id='b', project_name='客户中心'),
                      dict(id='c', title='排查导入问题', status='in_progress', created_at='2024-12-02',
                           project_id='a', project_name='结算服务', progress=45, blocked_reason='等待对方确认'),
                      dict(id='d', title='补齐回访流程', status='todo', created_at='2024-12-02',
                           start_date='2024-12-09', project_id='b', project_name='客户中心'),
                      dict(id='e', title='仍是草稿', status='draft', created_at='2024-12-02'),
                  ])
    body = render_stage_email(report)
    intro = body.split('本周完成工作')[0]
    assert '结算服务' in intro and '客户中心' in intro
    assert '已完成 2 项' in intro and '未完成 1 项' in intro and '66.7%' in intro
    assert '继续排查导入问题' in body and '12 月 9 日起补齐回访流程' in body
    assert '仍是草稿' not in body and '受阻于等待' not in body and '启动补齐' not in body
    assert '补齐回访流程' not in body.split('工作明细与进度')[-1]


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_personal_report_captures_only_latest_authorized_return_reason(ext_ctx, cadence):
    db, admin, alice, bob, *_ = ext_ctx
    owner = TaskService(db, principal_for_user(admin))
    worker = TaskService(db, principal_for_user(alice))
    task = ext_draft(db, admin, '对账结果导出')
    for service, action, fields in [
        (owner, 'publish', {}), (worker, 'start', {}),
        (worker, 'submit', {'summary': '初次交付'}), (owner, 'reject', {'reason': '缺少字段说明'}),
        (worker, 'submit', {'summary': '已补充字段说明'}), (owner, 'reject', {'reason': '缺少导出核对结果'}),
    ]:
        task = service.action(task['id'], action, {'expected_version': task['version'], **fields})
    db.add_all([TaskEvent(task_id=task['id'], actor_id=bob.id, action='progress', details={'note': '其他人的进展'}),
                WorkLog(task_id=task['id'], user_id=bob.id, work_date=task['created_at'][:10],
                        minutes=30, note='其他人的工作日志')])
    db.commit()
    team = stage_report(db, principal_for_user(admin), 'team', 'team', cadence)
    own = stage_report(db, principal_for_user(alice), 'team', 'personal', cadence, generate=True)
    assert own['stage']['unfinished'][0]['reason'] == team['stage']['unfinished'][0]['reason']
    assert '缺少导出核对结果' in own['stage']['unfinished'][0]['summary']
    stored = db.get(ReportSnapshot, own['snapshot_id']).data
    assert '缺少导出核对结果' in render_stage_email(stored)
    for private in ('其他人的工作日志', '其他人的进展', '缺少字段说明'):
        assert private not in str(stored)


def test_old_personal_snapshot_without_reviewer_text_does_not_claim_unrecorded_reason():
    raw = dict(start='2024-12-01', end='2025-01-01', next_end='2025-02-01', cadence='monthly',
               cutoff='2024-12-05T12:00:00Z', tasks=[
                   dict(id='reviewed', title='核对报表', status='in_progress', progress=90,
                        returned_for_changes=True, created_at='2024-12-01', events=[]),
               ])
    assert compose_stage(raw)['unfinished'][0]['reason'] == '验收退回，本版未含原因'


@pytest.mark.parametrize('kind,user_id,path', [
    ('team', 'admin', '/api/v1/reports/weekly/export'),
    ('personal', 'alice', '/api/v1/reports/personal/export'),
])
@pytest.mark.parametrize('format', ['docx', 'xlsx'])
def test_weekly_detail_exports_pin_history_and_recheck_access(api_ctx, kind, user_id, path, format):
    client, login, factory, _ = api_ctx
    _fixtures(factory)
    login(user_id)
    params = dict(team_id='team', week_start='2024-12-30', format=format)
    if kind == 'personal':
        params['user_id'] = user_id
    with factory() as db:
        actor = principal_for_user(db.get(User, user_id))
        args = (db, actor, 'team', kind, 'weekly')
        first = stage_report(*args, date=params['week_start'], generate=True)
        db.get(Task, 'blocked').title = '第二版退款处理'
        db.commit()
        second = stage_report(*args, date=params['week_start'], generate=True, refresh=True)
        assert first['snapshot_id'] != second['snapshot_id']
    pinned = dict(params, snapshot_id=first['snapshot_id'])

    def read(query):
        response = client.get(path, params=query)
        assert response.status_code == 200, response.text[:80]
        stream = BytesIO(response.content)
        if format == 'docx':
            return '\n'.join(p.text for p in Document(stream).paragraphs)
        return str(list(load_workbook(stream)['任务明细'].values))

    old, latest = read(pinned), read(params)
    assert '退款审核' in old and '第二版退款处理' not in old
    assert '第二版退款处理' in latest and '退款审核' not in latest
    assert client.get(path, params=dict(pinned, week_start='2025-01-06')).status_code == 404
    assert client.get(path, params=dict(pinned, snapshot_id='missing')).status_code == 404
    with factory() as db:
        if kind == 'team':
            db.get(User, user_id).role = 'manager'
        db.delete(db.scalar(select(ProjectMember).filter_by(user_id=user_id)))
        db.commit()
    assert client.get(path, params=pinned).status_code in (403, 404)
