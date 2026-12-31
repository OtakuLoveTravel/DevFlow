"""空间控制面。先锁定当前资格，再原子建立专用项目、团队和映射。"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import TaskLease
from task_center.models import (
    AuditEvent, Customer, Project, ProjectCustomer, ProjectMember, ProjectTeam, Task, Team,
    TeamMember, User, now, uid,
)
from task_center.opc.models import Pilot, Receipt, Space, SpaceCustomer


def _label(value, limit=80):
    if (not isinstance(value, str) or not 0 < len(value.strip()) <= limit
            or any(ord(char) < 32 for char in value)):
        raise AppError("VALIDATION_ERROR", "请填写有效的名称或请求编号")
    return value.strip()


def _timezone(value):
    zone = _label(value, 64)
    try:
        ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise AppError("VALIDATION_ERROR", "请选择有效的时区") from exc
    return zone


def _version(actual, expected):
    if type(expected) is not int or actual != expected:
        raise AppError("VERSION_CONFLICT", "记录已更新，请刷新后重试", 409)


def _view(space):
    return {key: getattr(space, key) for key in (
        "id", "name", "timezone", "owner_id", "project_id", "team_id", "status", "version",
    )}


def _invalid_mapping():
    raise AppError("OPC_MAPPING_INVALID", "个人空间归属异常，已停止访问", 409)


def entry_flags(db, actor):
    """团队导航只收到入口资格，不读取个人名称、客户或项目标识。"""
    if (os.getenv("TASK_CENTER_OPC_ENABLED") != "1" or actor.role == "viewer"
            or actor.agent_id or actor.delegated_by):
        return {}
    return dict(opc_admin=actor.role == "admin",
                opc_available=bool(db.scalar(select(Pilot.enabled).filter_by(user_id=actor.id))))


class SpaceService:
    def __init__(self, db, actor):
        self.db, self.actor = db, actor

    @contextmanager
    def _transaction(self):
        try:
            connection = self.db.connection()
            if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            yield
            if self.db.info.get("opc_dispatch"):
                self.db.flush()
            else:
                self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise AppError("OPC_BINDING_CONFLICT", "无法建立唯一空间归属，请重新核对", 409) from exc
        except Exception:
            self.db.rollback()
            raise

    def _human(self):
        user = self.db.get(User, self.actor.id, populate_existing=True)
        if (self.actor.agent_id or self.actor.delegated_by or not user or not user.active
                or user.role == "viewer" or self.actor.role != user.role):
            raise AppError("FORBIDDEN", "仅本人可以操作个人空间", 403)
        return user

    def _enabled(self):
        user = self._human()
        if os.getenv("TASK_CENTER_OPC_ENABLED") != "1":
            return False
        return bool(self.db.scalar(select(Pilot.enabled).filter_by(user_id=user.id)))

    def _check(self):
        if not self._enabled():
            raise AppError("OPC_DISABLED", "个人空间入口未开放", 403)

    def pilot(self, user_id):
        if self._human().role != "admin":
            raise AppError("FORBIDDEN", "仅管理员可查看试点资格", 403)
        if not self.db.get(User, user_id):
            raise AppError("NOT_FOUND", "成员不存在", 404)
        row = self.db.get(Pilot, user_id, populate_existing=True)
        return dict(user_id=user_id, enabled=bool(row and row.enabled), version=row.version if row else 0,
                    server_enabled=os.getenv("TASK_CENTER_OPC_ENABLED") == "1")

    def set_pilot(self, user_id, enabled, expected_version):
        with self._transaction():
            if self._human().role != "admin":
                raise AppError("FORBIDDEN", "仅管理员可维护试点资格", 403)
            if type(enabled) is not bool:
                raise AppError("VALIDATION_ERROR", "试点状态无效")
            target = self.db.get(User, user_id, populate_existing=True)
            if not target or (enabled and (not target.active or target.role == "viewer")):
                raise AppError("VALIDATION_ERROR", "请选择在职且可执行工作的成员")
            pilot = self.db.get(Pilot, user_id, populate_existing=True)
            _version(pilot.version if pilot else 0, expected_version)
            if not pilot:
                pilot = Pilot(user_id=user_id)
                self.db.add(pilot)
            pilot.enabled, pilot.version = enabled, expected_version + 1
            pilot.changed_at, pilot.changed_by = now(), self.actor.id
            result = dict(user_id=user_id, enabled=enabled, version=pilot.version)
            self.db.add(AuditEvent(actor_id=self.actor.id, action="opc.pilot", details=result))
        return result

    def _mine(self):
        owner = self.actor.id
        space = self.db.scalar(select(Space).filter_by(owner_id=owner).execution_options(populate_existing=True))
        # 只核实本人及其精确映射，不把专用 ORM 实体放入团队会话的 identity map。
        teams, projects = Team.__table__.c, Project.__table__.c
        mapping, membership, team_members = ProjectTeam.__table__.c, ProjectMember.__table__.c, TeamMember.__table__.c
        if not space:
            if self.db.scalar(select(teams.id).where(teams.manager_id == owner, teams.id.startswith("opc:t:"))):
                _invalid_mapping()
            return None
        project, team = space.project_id, space.team_id
        links = self.db.execute(select(mapping.project_id, mapping.team_id).where(
            or_(mapping.project_id == project, mapping.team_id == team))).all()
        members = self.db.execute(select(membership.user_id, membership.role)
                                  .where(membership.project_id == project)).all()
        roster = self.db.scalars(select(team_members.user_id).where(team_members.team_id == team)).all()
        if (project != "opc:p:" + space.id or team != "opc:t:" + space.id
                or not self.db.scalar(select(projects.id).where(projects.id == project))
                or self.db.scalar(select(teams.manager_id).where(teams.id == team)) != owner
                or links != [(project, team)] or members != [(owner, "manager")] or roster != [owner]):
            _invalid_mapping()
        return space

    def current(self):
        if not self._enabled():
            return {"enabled": False, "space": None}
        space = self._mine()
        return dict(enabled=True, owner_id=self.actor.id, space=_view(space) if space else None,
                    device_busy=self._team_busy(), customers=self._customers(space) if space else [])

    def _team_busy(self):
        from task_center.entrypoints.mcp.service import lease_is_current
        # 只读复核现有租约，不续期、不释放，也不返回任务或执行凭据。
        query = select(TaskLease, Task).join(Task, Task.id == TaskLease.task_id).where(
            TaskLease.assignee_id == self.actor.id, TaskLease.active.is_(True))
        return any(lease_is_current(self.db, lease, task) for lease, task in self.db.execute(query))

    def require(self, space_id, *, active=True):
        self._check()
        space = self._mine()
        if not space or space.id != space_id:
            raise AppError("NOT_FOUND", "空间不存在或无权访问", 404)
        if active and space.status != "active":
            raise AppError("OPC_ARCHIVED", "个人空间已归档", 409)
        return space

    def _receipt(self, operation, key, *args):
        key = _label(key, 128)
        digest = sha256(json.dumps(args, ensure_ascii=False).encode()).hexdigest()
        fields = dict(actor_id=self.actor.id, operation=operation, request_id=key)
        old = self.db.scalar(select(Receipt).filter_by(**fields))
        if old and old.fingerprint != digest:
            raise AppError("IDEMPOTENCY_KEY_REUSED", "请求编号已用于其他参数", 409)
        if old and old.result_id:
            from task_center.opc.replays import web
            web(self.db,old,args)
        return old or Receipt(id=uid(), fingerprint=digest, created_at=now(), **fields)

    def _save(self, receipt, space_id, result_id):
        if receipt.result_id:
            if (receipt.space_id, receipt.result_id) != (space_id, result_id):
                _invalid_mapping()
            return
        receipt.space_id, receipt.result_id = space_id, result_id
        self.db.add(receipt)

    def create(self, name, timezone, request_id):
        with self._transaction():
            self._check()
            name, timezone = _label(name), _timezone(timezone)
            receipt = self._receipt("create", request_id, name, timezone)
            space = self._mine()
            if space:
                if space.status != "active":
                    raise AppError("OPC_ARCHIVED", "个人空间已归档", 409)
                if (name, timezone) != (space.name, space.timezone):
                    raise AppError("OPC_SPACE_EXISTS", "已有个人空间，请刷新查看", 409)
            else:
                if receipt.result_id:
                    _invalid_mapping()
                ident, owner = uid(), self.actor.id
                project, team = "opc:p:" + ident, "opc:t:" + ident
                self.db.execute(Project.__table__.insert().values(id=project, name=project))
                self.db.execute(Team.__table__.insert().values(id=team, name=team, manager_id=owner))
                self.db.execute(ProjectMember.__table__.insert().values(project_id=project, user_id=owner, role="manager"))
                self.db.execute(TeamMember.__table__.insert().values(team_id=team, user_id=owner, role="member"))
                self.db.execute(ProjectTeam.__table__.insert().values(project_id=project, team_id=team))
                space = Space(id=ident, owner_id=owner, project_id=project, team_id=team, name=name,
                              timezone=timezone, status="active", version=1, created_at=now())
                self.db.add(space)
                self.db.flush()
            self._save(receipt, space.id, space.id)
            result = _view(space)
        return result

    def archive(self, space_id, expected_version, request_id):
        with self._transaction():
            space = self.require(space_id, active=False)
            receipt = self._receipt("archive", request_id, space.id, expected_version)
            if not receipt.result_id:
                _version(space.version, expected_version)
                if space.status == "archived":
                    raise AppError("OPC_ARCHIVED", "个人空间已归档", 409)
                tasks, leases = Task.__table__.c, TaskLease.__table__.c
                running = self.db.scalar(select(tasks.id).outerjoin(TaskLease.__table__, leases.task_id == tasks.id)
                                         .where(tasks.project_id == space.project_id,
                                                or_(tasks.status == "in_progress", leases.active.is_(True))))
                if running:
                    raise AppError("OPC_BUSY", "请先核实并停止在途执行", 409)
                space.status, space.archived_at = "archived", now()
                space.version += 1
            self._save(receipt, space.id, space.id)
            result = _view(space)
        return result

    def add_customer(self, space_id, name, request_id):
        with self._transaction():
            space = self.require(space_id)
            name = _label(name)
            receipt = self._receipt("customer", request_id, space.id, name)
            if receipt.result_id:
                found = next((row for row in self.customers(space_id) if row["id"] == receipt.result_id), None)
                if not found:
                    _invalid_mapping()
                return found
            # 全局客户名唯一。外键使用专用标识，显示名仅存于本空间，允许客户同名。
            ident = f"opc:c:{space.id}:{uid()}"
            self.db.execute(Customer.__table__.insert().values(id=ident, name=ident))
            self.db.execute(ProjectCustomer.__table__.insert().values(project_id=space.project_id, customer_id=ident))
            self.db.add(SpaceCustomer(id=ident, space_id=space.id, name=name, created_at=now()))
            self._save(receipt, space.id, ident)
        return {"id": ident, "name": name}

    def customers(self, space_id):
        space = self.require(space_id, active=False)
        return self._customers(space)

    def _customers(self, space):
        links = ProjectCustomer.__table__
        rows = self.db.execute(select(SpaceCustomer.id, SpaceCustomer.name, links.c.project_id)
                               .outerjoin(links, links.c.customer_id == SpaceCustomer.id)
                               .where(SpaceCustomer.space_id == space.id)
                               .order_by(SpaceCustomer.name, SpaceCustomer.id)).all()
        if any(project != space.project_id for _, _, project in rows):
            _invalid_mapping()
        return [{"id": ident, "name": name} for ident, name, _ in rows]
