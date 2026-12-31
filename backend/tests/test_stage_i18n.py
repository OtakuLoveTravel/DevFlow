from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document
from openpyxl import load_workbook

from test_api import api_ctx
from test_stage_reports import API, PARAMS, _fixtures, _task
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.report_delivery import report_email


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
def test_localized_snapshot_does_not_change_scope_or_facts(api_ctx, cadence, monkeypatch):
    client, login, factory, _ = api_ctx
    monkeypatch.delenv('TASK_CENTER_PUBLIC_URL', raising=False)
    _fixtures(factory)
    login('alice')
    headers = {'Accept-Language': 'en-US'}
    params = dict(PARAMS, cadence=cadence)
    saved = client.post(API + '/generate', json=params).json()
    params['snapshot_id'] = saved['snapshot_id']
    en = client.get(API, params=params, headers=headers).json()
    assert en['stage']['totals'] == saved['stage']['totals']
    assert 'Completed' in en['stage']['summary']
    assert '等待接口字段确认' in en['stage']['summary']
    assert client.get(API, params=dict(params, user_id='bob'), headers=headers).status_code == 403
    word = Document(BytesIO(client.get(API + '/export', params=params, headers=headers).content))
    text = '\n'.join(p.text for p in word.paragraphs)
    assert 'Completed this' in text and '订单导出' in text and '补充按月筛选' in text
    assert '其他成员的任务' not in text
    book = load_workbook(BytesIO(client.get(API + '/export', params=dict(params, format='xlsx'), headers=headers).content))
    assert book.sheetnames[0] == 'Summary'
    assert book.worksheets[1]['C1'].value == 'Task'
    assert book.worksheets[1]['E2'].value == 'Completed'
    assert next(c for c in book.worksheets[2]['C'] if c.value == '=1+2').data_type == 's'
    with factory() as db:
        snapshot = db.get(ReportSnapshot, params['snapshot_id'])
        original = deepcopy(snapshot.data)
        message = report_email(snapshot, 'en-US')
        assert 'Completed this' in message and '订单导出' in message and 'Sign in' in message
        assert '其他成员的任务' not in message
        assert '登录' in report_email(snapshot)
        assert snapshot.data == original
    assert client.get(API, params=params).json()['stage'] == saved['stage']


@pytest.mark.parametrize('cadence', ['weekly', 'monthly'])
@pytest.mark.parametrize('scope', ['personal', 'team'])
def test_self_recorded_completion_survives_grouping_and_localization(api_ctx, cadence, scope):
    client, login, factory, _ = api_ctx
    login('admin' if scope == 'team' else 'alice')
    with factory() as db:
        db.add_all([
            _task('self', '整理样表', 'accepted', recorded_by_self=True, completed_at='2025-01-05',
                  created_at='2025-01-06T01:00:00Z'),
            _task('legacy', '历史完成', 'accepted', completed_at='2025-01-04'),
            *[_task(str(i), name, 'accepted', accepted_at='2025-01-03T04:00:00Z')
              for i, name in enumerate(['导出数据','检查单据','确认格式','整理样表'])],
        ])
        db.commit()
    params = dict(PARAMS, date='2025-01-05', cadence=cadence, report_type=scope)
    saved = client.post(API + '/generate', json=params).json()
    stage = saved['stage']
    rows = {t['id']:t for t in stage['completed']}
    assert stage['totals']['completed'] == stage['totals']['total'] == 6
    assert [t['id'] for t in rows.values() if t.get('recorded_by_self')] == ['self']
    assert rows['self']['completed_at'] == '2025-01-05' and rows['self']['recorded_at'].startswith('2025-01-06')
    assert not rows['self'].get('accepted_at') and not rows['legacy'].get('accepted_at')
    assert '本人补录' in stage['summary']
    points = stage['sections']['completed'][0]['points']
    assert any('其中本人补录 1 项' in p and '未经评审' in p for p in points)
    assert sum('样表' in p for p in points) == 2
    params['snapshot_id'] = saved['snapshot_id']
    with factory() as db:
        snapshot = db.get(ReportSnapshot, params['snapshot_id'])
        original = deepcopy(snapshot.data)
        for language, marker in [('zh-CN','本人补录'), ('en-US','Self-recorded')]:
            headers = {'Accept-Language':language}
            message = report_email(snapshot, language)
            assert marker in message and 'Delivered: 整理样表' not in message
            if cadence == 'weekly' and language == 'zh-CN':
                assert '状态：已完成（本人补录，未经评审）' in message
            word = Document(BytesIO(client.get(API + '/export', params=params, headers=headers).content))
            assert marker in '\n'.join(p.text for p in word.paragraphs)
            response = client.get(API + '/export', params=dict(params,format='xlsx'), headers=headers)
            sheet = load_workbook(BytesIO(response.content)).worksheets[1]
            labels = {row[1]:row[4] for row in list(sheet.values)[1:]}
            assert [key for key, value in labels.items() if marker in value] == ['T-self']
            assert sheet['M2'].value.startswith('2025-01-06')
            assert not sheet['M3'].value
        assert snapshot.data == original


def test_daily_email_uses_explicit_recipient_language(monkeypatch):
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://example.org')
    report = ReportSnapshot(id='v1', team_id='t', cadence='daily', week_start='2025-03-10',
                            cutoff='2025-03-10T08:00:00Z', data={
        'team_name': '项目甲', 'subject_user_name': None, 'totals': {'actual_minutes': 32},
        'tasks': [{'id': 't1', 'number': 'A1'}],
        'sections': {k: ['t1'] if k == 'added' else [] for k in
                     ('added', 'completed', 'progressed', 'blocked', 'pending_review', 'carryover', 'next_day')}})
    english = report_email(report, 'en-US')
    assert 'Team daily report' in english and '32 min' not in english and 'A1' in english
    assert 'snapshot_id=v1' in english and 'Download Word report' in english
    assert '团队日报' in report_email(report)
