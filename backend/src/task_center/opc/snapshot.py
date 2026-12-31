"""按只读备份本身判定网页可见内容。离线清单、摘要核验和恢复始终覆盖全卷。"""
import json

from task_center.opc.scope import PRIVATE_TASK_SQL
from task_center.opc.visibility import contains_personal_scope


def private_files(conn):
    # 同一文件即使也关联普通任务，只要有个人任务引用就从团队清单中移除。
    if not conn.execute(f"SELECT 1 FROM tasks WHERE {PRIVATE_TASK_SQL} LIMIT 1").fetchone():
        return set()
    return {row[0] for row in conn.execute(f"""
        WITH personal AS (SELECT id FROM tasks WHERE {PRIVATE_TASK_SQL})
        SELECT id FROM files WHERE task_id IN personal
        UNION SELECT file_id FROM task_files WHERE task_id IN personal
        UNION SELECT j.value FROM deliveries d, json_each(d.file_ids) j WHERE d.task_id IN personal
    """)}


def team_counts(conn):
    """仅用于已验证恢复卷的网页预览，不能用作物理恢复的完整性结论。"""
    def count(sql):
        return conn.execute(sql).fetchone()[0]

    # 项目、团队为空的历史数据也保留原计数。NOT IN 的子查询只读取非空主键。
    tasks = f"SELECT id FROM tasks WHERE {PRIVATE_TASK_SQL}"
    hidden = private_files(conn)
    reports = 0
    for team, payload in conn.execute("SELECT team_id,data FROM report_snapshots"):
        if str(team).startswith("opc:t:"):
            continue
        try:
            if not contains_personal_scope(json.loads(payload or "{}") or {}):
                reports += 1
        except (ValueError, TypeError, AttributeError):
            # 无法确定原范围的历史快照不计入团队统计，仍保留在恢复卷中。
            continue
    total, ready = conn.execute("SELECT count(*), count(*) FILTER (WHERE ready=1) FROM files").fetchone()
    if hidden:
        for fid, is_ready in conn.execute("SELECT id,ready FROM files"):
            if fid in hidden:
                total -= 1
                ready -= int(bool(is_ready))
    return {
        "users": count("SELECT count(*) FROM users"),
        "projects": count("SELECT count(*) FROM projects WHERE substr(id,1,6)!='opc:p:'"),
        "tasks": count("SELECT count(*) FROM tasks") - count(f"SELECT count(*) FROM ({tasks})"),
        "deliveries": count(f"SELECT count(*) FROM deliveries WHERE task_id NOT IN ({tasks})"),
        "files": total,
        "ready_files": ready,
        "report_snapshots": reports,
    }
