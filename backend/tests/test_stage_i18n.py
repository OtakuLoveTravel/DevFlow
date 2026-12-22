from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document
from openpyxl import load_workbook

from test_api import api_ctx
from test_stage_reports import API, PARAMS, _fixtures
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
