from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace


def test_user_fields_are_excel_text_not_formulas():
    from task_center.integrations.reporting import build_excel
    from openpyxl import load_workbook
    report = {'tasks': [{'number':'TC-1','title':'=HYPERLINK("https://evil")','status':'todo','estimated_minutes':60}], 'totals': {}, 'by_member': [], 'by_project': [], 'filters':{}}
    workbook = load_workbook(BytesIO(build_excel(report)))
    cells = list(workbook['任务明细'].values)
    assert any('=HYPERLINK' in str(v) for row in cells for v in row)
    for row in workbook['任务明细']:
        for cell in row:
            assert cell.data_type != 'f'


def test_beijing_period_boundary():
    from task_center.integrations.reporting import in_period
    assert in_period('2026-12-31T16:00:00+00:00', '2027-01-01', '2027-01-02')
    assert not in_period('2026-12-31T15:59:59+00:00', '2027-01-01', '2027-01-02')
    assert not in_period('2027-01-01T16:00:00+00:00', '2027-01-01', '2027-01-02')


def test_partial_model_output_does_not_create_invented_drafts():
    from task_center.integrations.assistant import extract_drafts
    assert extract_drafts('供应商暂不可用') == []
    assert extract_drafts('{"drafts": [') == []
    assert extract_drafts('```json\n{"drafts":[{"title":"真实草稿"}]}\n```') == [{'title':'真实草稿'}]


def test_smtp_missing_secret_does_not_send():
    import pytest
    from task_center.integrations.mail import secret_value
    from task_center.core.errors import AppError
    account = SimpleNamespace(secret_env='TASK_CENTER_ABSENT_TEST_SECRET', secret_file='', encrypted_secret='')
    with pytest.raises(AppError) as error:
        secret_value(account)
    assert error.value.code == 'MAIL_SECRET_MISSING'
