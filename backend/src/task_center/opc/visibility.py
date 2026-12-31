"""业务缓存只保留当前读者和具体权限范围。历史版本仍按原团队权限复核。"""
import hashlib
import json

from task_center.core.errors import AppError
from task_center.opc.scope import personal_project, personal_reference


def team_key(user_id, permissions):
    """根据现有授权计算稳定版本，不另存会落后于成员变更的计数器。"""
    payload = json.dumps([user_id, "team", permissions], sort_keys=True, separators=(",", ":"))
    return dict(user_id=user_id, space="team", version=hashlib.sha256(payload.encode()).hexdigest()[:24])


def team_scope_version(actor, projects, teams):
    # 使用 bootstrap 本身已批量加载的授权，不为每个成员追加查询。
    def role(row):
        return next((m["role"] for m in row["members"] if m["user_id"] == actor.id), None)

    permissions = dict(
        role=actor.role,
        projects=sorted((p["id"], p["status"], role(p), sorted(p["team_ids"]),
                         sorted(c["customer_id"] for c in p["customer_links"])) for p in projects),
        teams=sorted((t["id"], role(t), t["manager_id"] == actor.id) for t in teams),
    )
    return team_key(actor.id, permissions)["version"]


def require_team_filters(filters):
    # 后台报告使用项目数组，网页通常传单个 ID。
    for name in ("project_id", "customer_id", "team_id", "owner_team_id"):
        value = filters.get(name)
        for ident in value if isinstance(value, (list, tuple, set)) else (value,):
            if personal_reference({name: ident}):
                raise AppError("NOT_FOUND", "未找到该范围", 404)


def contains_personal_scope(data):
    """旧快照可能只剩汇总行。即使任务明细为空也不能信任这些历史字段。"""
    if personal_reference(data) or personal_reference(data.get("filters") or {}):
        return True
    for group in ("_team_project_ids", "_project_ids"):
        if any(personal_project(ident) for ident in data.get(group) or ()):
            return True
    return any(personal_reference(row)
               for key in ("tasks", "recorded_tasks", "by_project", "by_team", "by_customer", "worklogs")
               for row in data.get(key) or ())


def require_team_report(data):
    if contains_personal_scope(data):
        raise AppError("SNAPSHOT_SCOPE_CHANGED", "报告授权范围已变化，请重新生成", 403)
