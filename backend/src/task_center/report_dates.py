"""报表和清单只读日期转换。写入校验保留在任务服务。"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from task_center.core.errors import AppError

SHANGHAI = ZoneInfo('Asia/Shanghai')


def report_day(value):
    """报告只读转换，兼容历史紧凑日期和 ISO 周日期，时间戳按北京时间归日。"""
    if not value:
        return None
    try:
        if 'T' in str(value) or ' ' in str(value):
            stamp = datetime.fromisoformat(str(value).replace('Z','+00:00'))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            return stamp.astimezone(SHANGHAI).date().isoformat()
        return date.fromisoformat(str(value)).isoformat()
    except (ValueError, OverflowError):
        return None


def weekly_start(value, *, align=True):
    """团队和个人周报还需要取下一周的结束边界。"""
    try:
        start = date.fromisoformat(value) if value else datetime.now(SHANGHAI).date()
        if align:
            start -= timedelta(days=start.weekday())
        if start > date.max - timedelta(days=14):
            raise ValueError()
        return start
    except (ValueError, TypeError, OverflowError):
        raise AppError('VALIDATION_ERROR','周起始日期不正确')
