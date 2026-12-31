"""归档材料没有执行归属。新提交以结构化来源为准，旧导入只生成第一版。"""
from sqlalchemy import func

from task_center.models import ARCHIVED_DELIVERY, Delivery


_SUBMISSION_MODES = ('direct', 'proxy')


def archived(row):
    """同时用于数据库记录和已固定的报告快照，不回填旧交付的归属。"""
    get = row.get if isinstance(row, dict) else lambda key: getattr(row, key)
    mode = (get('attribution') or {}).get('mode')
    if mode in _SUBMISSION_MODES:
        return False
    if mode == 'archive':
        return True
    return get('version') in (1, None) and get('summary') == ARCHIVED_DELIVERY


def archived_sql():
    """和 archived 同义，确保缺少归属或摘要时仍返回明确的布尔值。"""
    mode = func.coalesce(Delivery.attribution['mode'].as_string(), '')
    return ((mode == 'archive') |
            (mode.not_in(_SUBMISSION_MODES) & (func.coalesce(Delivery.version, 1) == 1) &
             Delivery.summary.is_not_distinct_from(ARCHIVED_DELIVERY)))
