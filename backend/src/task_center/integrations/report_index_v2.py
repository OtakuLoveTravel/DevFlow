"""0046 个人周报的仅代录任务也必须纳入历史授权复核，只索引任务 ID。"""
from task_center.integrations import report_index_v1 as v1

_KEY = "'worklogs', (SELECT"
_EXTRA = """'recorded_tasks', (SELECT json_group_array(json_object('id', json_extract(r.value, '$.id')))
             FROM json_each(NEW.data, '$.recorded_tasks') AS r),
    """
# 保留旧迁移使用的 v1 SQL。仅替换插入和更新触发器中的 JSON 投影。
TRIGGERS = [sql.replace(_KEY, _EXTRA + _KEY, 1) for sql in v1.CREATE_SQL[:-1]]
CREATE_SQL = [*TRIGGERS, v1.CREATE_SQL[-1].replace(_KEY, _EXTRA.replace('NEW.data','report_snapshots.data') + _KEY, 1)]
