"""0023 与全新 SQLite 数据库共用的报告历史索引定义。

这里只复制用于复核权限的引用。角色、当前可见任务与附件授权仍在每次请求时计算。
后续变更引用格式需用新迁移重建，保持本版本的历史升级路径不变。
"""

INDEX_NAME = 'ix_report_snapshots_history'
# 把正文之外的列表字段放在同一索引中，避免查询个人历史时也要翻过整个团队的报告正文。
INDEX_COLUMNS = ('team_id', 'cadence', 'subject_user_id', 'week_start', 'revision', 'created_at',
                 'id', 'snapshot_key', 'cutoff', 'supersedes_id')

# 旧快照可能没有 _team_project_ids。保留 by_project，区分缺失成员名与显式 null。
_PROJECTION = """
json_object(
    'tasks', (SELECT json_group_array(json_object(
        'id', json_extract(t.value, '$.id'),
        'project_id', json_extract(t.value, '$.project_id'),
        'attachments', (SELECT json_group_array(json_object('id', json_extract(a.value, '$.id')))
                        FROM json_each(t.value, '$.attachments') AS a)))
        FROM json_each(report_snapshots.data, '$.tasks') AS t),
    'worklogs', (SELECT json_group_array(json_object(
        'id', json_extract(w.value, '$.id'),
        'task_id', json_extract(w.value, '$.task_id'),
        'user_id', json_extract(w.value, '$.user_id')))
        FROM json_each(report_snapshots.data, '$.worklogs') AS w),
    'by_project', (SELECT json_group_array(json_object('project_id', json_extract(p.value, '$.project_id')))
                   FROM json_each(report_snapshots.data, '$.by_project') AS p),
    '_team_project_ids', json_extract(report_snapshots.data, '$._team_project_ids'),
    '_project_ids', json_extract(report_snapshots.data, '$._project_ids'),
    '_has_subject_name', json_type(report_snapshots.data, '$.subject_user_name') IS NOT NULL,
    'subject_user_name', json_extract(report_snapshots.data, '$.subject_user_name')
)
"""
_NEW = _PROJECTION.replace('report_snapshots.data', 'NEW.data')
_INSERT = f"INSERT INTO report_snapshot_refs(snapshot_id,data) VALUES (NEW.id,{_NEW});"

# 同事务维护，兼容直接写入 SQLite 和回滚。即使连接没有打开外键约束也同步移除旧引用。
_TRIGGERS = {
    'insert': ('INSERT', _INSERT),
    'update': ('UPDATE OF data, id', f"""
        DELETE FROM report_snapshot_refs WHERE snapshot_id IN (OLD.id, NEW.id);
        {_INSERT}"""),
    'delete': ('DELETE', 'DELETE FROM report_snapshot_refs WHERE snapshot_id=OLD.id;'),
}
CREATE_SQL = [
    f'CREATE TRIGGER report_snapshot_refs_{name} AFTER {operation} ON report_snapshots BEGIN {body} END'
    for name, (operation, body) in _TRIGGERS.items()
]
CREATE_SQL.append(f"""
    INSERT INTO report_snapshot_refs(snapshot_id,data)
    SELECT id, {_PROJECTION} FROM report_snapshots
""")
DROP_SQL = [f'DROP TRIGGER IF EXISTS report_snapshot_refs_{name}' for name in _TRIGGERS]
