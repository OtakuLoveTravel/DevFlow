"""界面业务消息按请求翻译，错误标识、旧客户端和自定义文本保持兼容。"""
import pytest

from task_center.i18n import current_locale, message


@pytest.mark.parametrize(('source', 'code', 'expected'), [
    ('当前密码错误', 'VALIDATION_ERROR', 'The current password is incorrect.'),
    ('项目至少需要一位负责人，最多100位', 'VALIDATION_ERROR', 'Select 1 to 100 project leads.'),
    ('前置任务尚未验收', 'INVALID_TRANSITION', 'Prerequisite tasks have not been approved yet.'),
    ('必须上传交付文件后送验', 'VALIDATION_ERROR', 'Upload deliverables before submitting for review.'),
    ('无权访问该项目', 'FORBIDDEN', 'You do not have access to this project.'),
    ('日报快照不存在', 'NOT_FOUND', 'Daily report snapshot not found.'),
    ('实施信息已更新，请刷新后重试', 'VERSION_CONFLICT', 'Deployment details changed. Refresh and try again.'),
    ('备份数据库完整性检查失败', 'BACKUP_INVALID', 'Backup database integrity check failed.'),
    ('未登记提示', 'UNKNOWN', '未登记提示'),
])
def test_error_specificity_and_locale_isolation(source, code, expected):
    assert message(source, code) == source
    token = current_locale.set('en-US')
    try:
        assert message(source, code) == expected
    finally:
        current_locale.reset(token)
    assert message(source, code) == source
