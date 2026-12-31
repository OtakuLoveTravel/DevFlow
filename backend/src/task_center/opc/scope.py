"""旧应用服务始终处于团队范围。个人标识不随资格、开关、归档或映射丢失而消失。

旧入口包括后台任务和 MCP，不能依赖 HTTP 中间件或请求携带的模式。
仅空间服务在确认本人后使用限定键的 Core 语句访问专用映射。
"""
from sqlalchemy import and_, event, func, literal, or_, select, text, true
from sqlalchemy.orm import Session, with_loader_criteria

from task_center.core.database import Base
from task_center.core.errors import AppError


_KEYS = {"projects": "opc:p:", "teams": "opc:t:", "customers": "opc:c:"}
_REFS = {"project_id": "opc:p:", "team_id": "opc:t:", "owner_team_id": "opc:t:", "customer_id": "opc:c:"}
_TASK_REFS = ("task_id", "source_task_id", "depends_on_id", "materialized_task_id")
# 静态条件与 0049 的 SQLite 局部索引一致。专用标识在映射缺失时仍生效。
PRIVATE_TASK_SQL = ("substr(project_id,1,6)='opc:p:' OR substr(owner_team_id,1,6)='opc:t:' "
                    "OR substr(customer_id,1,6)='opc:c:'")


def personal_project(value):
    return isinstance(value, str) and value.startswith("opc:p:")


def personal_reference(values):
    return any(isinstance(values.get(k), str) and values[k].startswith(prefix)
               for k, prefix in _REFS.items())


def _deny():
    raise AppError("NOT_FOUND", "记录不存在或无权访问", 404)


def _private_task(task):
    return or_(func.substr(task.project_id, 1, 6) == "opc:p:",
               func.substr(task.owner_team_id, 1, 6) == "opc:t:",
               func.substr(task.customer_id, 1, 6) == "opc:c:")


def _private_parent(key):
    parent = Base.metadata.tables["tasks"].alias()
    return select(1).where(parent.c.id == key, _private_task(parent.c)).exists()


def _private_link(file_id):
    links = Base.metadata.tables["task_files"].alias()
    return select(1).where(links.c.file_id == file_id, _private_parent(links.c.task_id)).exists()


def _private_delivery(file_id):
    # 旧交付有时只在 file_ids 中记载产物。先查专用任务，再按任务读取交付。
    # 非关联子查询在一条文件列表查询中只生成一次，排除 null 避免影响正常文件。
    tasks = Base.metadata.tables["tasks"].alias()
    deliveries = Base.metadata.tables["deliveries"].alias()
    ids = func.json_each(deliveries.c.file_ids).table_valued("value")
    personal = select(tasks.c.id).where(text(PRIVATE_TASK_SQL)).correlate(None)
    outputs = select(ids.c.value).select_from(deliveries.join(ids, true())).where(
        deliveries.c.task_id.in_(personal), ids.c.value.is_not(None)).correlate(None)
    return file_id.in_(outputs)


def _private_file(file):
    return or_(_private_parent(file.task_id), _private_link(file.id), _private_delivery(file.id))


def check_batch_scope(db, task_ids, file_ids=()):
    """混合批次在建立第一个租约、保存点或幂等回执前就必须整体拒绝。"""
    tasks, files = (Base.metadata.tables[t].c for t in ("tasks", "files"))
    if task_ids and db.scalar(select(1).where(tasks.id.in_(task_ids), _private_task(tasks)).limit(1)):
        _deny()
    if file_ids and db.scalar(select(1).where(files.id.in_(file_ids), _private_file(files)).limit(1)):
        _deny()


def _team_only(entity):
    name = getattr(entity, "__tablename__", "")
    if not name or name.startswith("opc_"):
        return true()
    criteria = []
    if name in _KEYS:
        criteria.append(func.substr(entity.id, 1, 6) != _KEYS[name])
    for key, prefix in _REFS.items():
        column = getattr(entity, key, None)
        if column is not None:
            criteria.append(or_(column.is_(None), func.substr(column, 1, 6) != prefix))
    for key in _TASK_REFS:
        column = getattr(entity, key, None)
        if column is not None:
            criteria.append(~_private_parent(column))
    if name == "files":
        # 仅通过 task_files 关联的文件也不能回落到“本人未关联文件”。
        criteria.extend((~_private_link(entity.id), ~_private_delivery(entity.id)))
    return and_(true(), *criteria)


_TEAM_SCOPE = with_loader_criteria(Base, lambda cls: _team_only(cls),
                                   include_aliases=True, propagate_to_loaders=False)


def _owned_tasks(project, team, customer, owner):
    t = Base.metadata.tables["tasks"].alias().c
    return select(t.id).where(t.project_id == project, t.owner_team_id == team, t.customer_id == customer,
                              t.created_by == owner).correlate(None)


def _ledger_only(entity, project, team, customer, owner):
    name = getattr(entity, "__tablename__", "")
    if not name or name.startswith("opc_"):
        return true()
    ids = dict(projects=project, teams=team, customers=customer, users=owner)
    criteria = []
    if name in ids:
        criteria.append(entity.id == ids[name])
    if name == "tasks":
        criteria.append(entity.created_by == owner)
    for key, value in dict(project_id=project, team_id=team, owner_team_id=team, customer_id=customer).items():
        if hasattr(entity, key):
            criteria.append(getattr(entity, key) == value)
    for key in _TASK_REFS:
        if hasattr(entity, key):
            criteria.append(getattr(entity, key).in_(_owned_tasks(project, team, customer, owner)))
    return and_(true(), *criteria)


class _LedgerSession(Session):
    """独立 identity map。由本人映射生成，调用方不能通过标志或请求参数切换读写范围。"""

    def __init__(self, *, space, customer, **kwargs):
        super().__init__(**kwargs)
        self.keys = dict(project_id=space.project_id, owner_team_id=space.team_id, customer_id=customer)
        self.owner = space.owner_id
        self.info["defer_commit"] = True
        self.scope = self._options()

    def outside(self, fields):
        return any(k in fields and fields[k] != v for k, v in self.keys.items())

    def _options(self):
        project, team, customer, owner = map(literal, (self.keys["project_id"], self.keys["owner_team_id"],
                                                      self.keys["customer_id"], self.owner))
        self.parents = _owned_tasks(project, team, customer, owner)
        return (with_loader_criteria(Base, lambda cls: _ledger_only(cls, project, team, customer, owner),
                                     include_aliases=True, propagate_to_loaders=False),)

    def check_writes(self):
        ids = set()
        for obj in self.new | self.dirty | self.deleted:
            row = vars(obj)
            if obj.__tablename__ == "tasks":
                if any(row.get(k) != v for k, v in self.keys.items()) or obj.created_by != self.owner:
                    _deny()
            elif row.get("task_id") and obj.__tablename__ not in ("task_links", "task_dependencies"):
                ids.add(row["task_id"])
            else:
                _deny()
            for key in ("user_id", "assignee_id", "acceptor_id", "created_by", "reviewer_id", "actor_id"):
                if row.get(key) not in (None, self.owner):
                    _deny()
        if ids and set(self.scalars(self.parents.where(self.parents.selected_columns.id.in_(ids)))) != ids:
            _deny()


@event.listens_for(Session, "do_orm_execute")
def _scope_legacy_queries(state):
    if state.is_orm_statement and (state.is_select or state.is_update or state.is_delete):
        options = state.session.scope if isinstance(state.session, _LedgerSession) else (_TEAM_SCOPE,)
        state.statement = state.statement.options(*options)


@event.listens_for(Session, "before_flush")
def _check_team_objects(session, *_):
    if isinstance(session, _LedgerSession):
        return session.check_writes()
    # insert 不走 ORM 查询条件。禁止新增关联，或将已有团队记录改挂个人项目。
    tasks, files = set(), set()
    for obj in session.new | session.dirty | session.deleted:
        if not isinstance(obj, Base) or obj.__tablename__.startswith("opc_"):
            continue
        prefix = _KEYS.get(obj.__tablename__)
        if (prefix and str(getattr(obj, "id", "")).startswith(prefix)) or personal_reference(vars(obj)):
            _deny()
        if obj.__tablename__ in ("task_links", "task_dependencies", "task_files", "files"):
            tasks.update(vars(obj)[key] for key in _TASK_REFS if vars(obj).get(key))
            if obj.__tablename__ == "task_files" and obj.file_id:
                files.add(obj.file_id)
    if tasks or files:
        check_batch_scope(session, tasks, files)
