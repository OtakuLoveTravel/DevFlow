"""个人目标。所有入口用同一来源键，服务端把一个目标绑定到一张正式任务。"""
from contextlib import contextmanager
from datetime import datetime
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from task_center.core.errors import AppError
from task_center.models import Task, TaskEvent, now, uid
from task_center.opc.models import Goal, Material, RoleRevision
from task_center.opc.scope import _LedgerSession
from task_center.opc.service import SpaceService, _invalid_mapping, _version
from task_center.services import TaskService


def missing():
    raise AppError("NOT_FOUND", "记录不存在或无权访问", 404)


def deadline(value, zone):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            return dt.astimezone(ZoneInfo(zone)).isoformat(timespec="seconds")
    except (ValueError, OverflowError):
        pass
    raise AppError("VALIDATION_ERROR", "请确认包含日期、时刻和时区的期限")


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def close_title(a, b):
    def normal(s):
        return re.sub(r"[\W_]", "", s.casefold())
    return SequenceMatcher(None, normal(a), normal(b), autojunk=False).ratio() >= 0.78


def material_ref(row):
    return {k: getattr(row, k) for k in ("id", "name", "version", "sha256", "customer_id", "created_at")}


class _PersonalTasks(TaskService):
    def _outside_scope(self, data):
        return not isinstance(self.db, _LedgerSession) or self.db.outside(data)

    def _notify(self, task, action, recipients=None):
        # 个人入口读取任务历史，不向团队发信、排队或推送。
        return None


class Goals(SpaceService):
    def home(self, *, active=True):
        self._check()
        space = self._mine()
        if not space:
            missing()
        if active and space.status != "active":
            raise AppError("OPC_ARCHIVED", "个人空间已归档", 409)
        return space

    def customer(self, space, ident, name=None):
        choices = [c for c in self._customers(space)
                   if (not ident or c["id"] == ident) and (not name or c["name"] == name)]
        if not (ident or name) or not choices:
            missing()
        if len(choices) != 1:
            raise AppError("CUSTOMER_AMBIGUOUS", "请明确选择同名客户", 409, {"choices": choices})
        return choices[0]

    @contextmanager
    def ledger(self, space, customer_id):
        # 以外层事务为提交边界。TaskService 的 finish 只 flush，失败连同目标和回执一起回滚。
        space = self.require(space.id)
        self.customer(space, customer_id)
        with _LedgerSession(bind=self.db.connection(), space=space, customer=customer_id,
                            join_transaction_mode="create_savepoint", expire_on_commit=False) as nested:
            with nested.begin():
                yield _PersonalTasks(nested, self.actor)

    def add_material(self, data):
        with self._transaction():
            space = self.require(data.space_id)
            self.customer(space, data.customer_id)
            if re.search(r"[/\\\x00-\x1f]", data.name) or data.name in (".", "..") or "\0" in data.content:
                raise AppError("VALIDATION_ERROR", "请使用普通文件名和文本材料")
            hash_ = sha256(data.content.encode()).hexdigest()
            receipt = self._receipt("material", data.request_id, space.id, data.customer_id, data.name, hash_)
            key = dict(space_id=space.id, customer_id=data.customer_id, name=data.name)
            if receipt.result_id:
                row = self.db.scalar(select(Material).filter_by(id=receipt.result_id, **key))
                if not row or row.sha256 != hash_:
                    _invalid_mapping()
            else:
                version = self.db.scalar(select(func.max(Material.version)).filter_by(**key)) or 0
                row = Material(**key, id=uid(), version=version + 1, sha256=hash_,
                               content=data.content, created_at=now())
                self.db.add(row)
                self._save(receipt, space.id, row.id)
            return material_ref(row)

    def materials(self, customer_id, ident=None):
        space = self.home(active=False)
        self.customer(space, customer_id)
        query = select(Material).filter_by(space_id=space.id, customer_id=customer_id)
        if ident:
            row = self.db.scalar(query.filter_by(id=ident))
            if not row:
                missing()
            return dict(**material_ref(row), content=row.content)
        return dict(items=[material_ref(m) for m in self.db.scalars(query.order_by(Material.name,
                                                                                  Material.version.desc()))])

    def evidence(self, space, customer, refs):
        if len({r.id for r in refs}) != len(refs):
            raise AppError("VALIDATION_ERROR", "材料重复")
        result = []
        for ref in refs:
            row = self.db.scalar(select(Material).filter_by(id=ref.id, space_id=space.id, customer_id=customer))
            if not row:
                missing()
            _version(row.version, ref.version)
            if sha256(row.content.encode()).hexdigest() != row.sha256:
                _invalid_mapping()
            result.append(dict(**material_ref(row), location=ref.location))
        return result

    def _query(self, space):
        return select(Goal).filter_by(space_id=space.id, owner_id=self.actor.id)

    def find(self, space, ident):
        row = self.db.scalar(self._query(space).filter_by(id=ident))
        if not row:
            missing()
        return row

    def matching(self, space, customer, title, exclude=None):
        t = Task.__table__.c
        rows = self.db.execute(select(Goal.id, Goal.title, t.status).join(Task.__table__, t.id == Goal.task_id)
            .where(Goal.space_id == space.id, Goal.owner_id == self.actor.id, Goal.customer_id == customer,
                   t.project_id == space.project_id, t.owner_team_id == space.team_id, t.customer_id == customer,
                   t.created_by == self.actor.id, t.status.notin_(("accepted", "cancelled")), Goal.id != exclude)
            .order_by(Goal.created_at.desc(), Goal.id))
        return [dict(id=i, title=name, status=status) for i, name, status in rows if close_title(name, title)][:10]

    def create_goal(self, data):
        with self._transaction():
            space = self.require(data.space_id)
            receipt = self._receipt("goal", data.request_id, data.model_dump(exclude={"request_id"}))
            customer = self.customer(space, data.customer_id, data.customer_name)["id"]
            refs = self.evidence(space, customer, data.materials)
            due_at = deadline(data.due_at, space.timezone)
            source = dict(channel=data.channel, source_id=data.source_id)
            summary = digest([customer, data.title, due_at, data.criteria, refs, source])
            row = self.db.scalar(self._query(space).filter_by(**source))
            if row:
                if row.customer_id != customer or row.source_digest != summary:
                    raise AppError("SOURCE_CONFLICT", "该来源已保存其他内容，请核对原单", 409)
            else:
                if receipt.result_id:
                    _invalid_mapping()
                matches = self.matching(space, customer, data.title)
                if matches and not data.confirm_new:
                    raise AppError("GOAL_SIMILAR", "已有相似的未结单，请打开原单或确认另存", 409,
                                   {"matches": matches})
                if len(set(data.criteria)) != len(data.criteria):
                    raise AppError("VALIDATION_ERROR", "验收项重复")
                with self.ledger(space, customer) as tasks:
                    task = tasks.create_task(dict(project_id=space.project_id, owner_team_id=space.team_id,
                        customer_id=customer, title=data.title, type="document", description=data.title,
                        acceptance_criteria="\n".join(data.criteria), deliverable="按验收项交付可核对的文件和清单",
                        due_date=due_at[:10], require_file=True, assignee_id=self.actor.id, acceptor_id=self.actor.id))
                manager = self.db.scalar(select(func.max(RoleRevision.version)).filter_by(space_id=space.id, role="manager"))
                row = Goal(id=uid(), space_id=space.id, owner_id=self.actor.id, customer_id=customer, manager_version=manager or 1,
                           task_id=task["id"], title=data.title, due_at=due_at, criteria=data.criteria,
                           materials=refs, source_digest=summary, version=1, created_at=now(), **source)
                self.db.add(row)
                self.db.flush()
            self._save(receipt, space.id, row.id)
            return self.view(space, row)

    def task(self, space, row):
        t = Task.__table__.c
        fields = ("id", "number", "type", "status", "version", "require_file", "assignee_id", "acceptor_id",
                  "ai_execution_confirmed", "blocked_reason", "updated_at")
        task = self.db.execute(select(*(t[k] for k in fields)).where(
            t.id == row.task_id, t.project_id == space.project_id, t.owner_team_id == space.team_id,
            t.customer_id == row.customer_id, t.created_by == self.actor.id, t.type == "document",
            t.assignee_id == self.actor.id, t.acceptor_id == self.actor.id)).mappings().one_or_none()
        if not task:
            _invalid_mapping()
        return dict(task)

    def view(self, space, row):
        from task_center.opc.plans import latest, plan_view
        customer = self.customer(space, row.customer_id)
        task = self.task(space, row)
        plan = latest(self.db, row)
        e = TaskEvent.__table__.c
        history = self.db.execute(select(e.action, e.created_at).where(e.task_id == row.task_id)
                                  .order_by(e.created_at, e.id)).mappings()
        result = dict(id=row.id, version=row.version, space_id=space.id, owner_id=row.owner_id, customer=customer,
                    plan=plan_view(plan) if plan else None,
                    title=row.title, due_at=row.due_at, criteria=row.criteria, materials=row.materials,
                    channel=row.channel, source_id=row.source_id, source_digest=row.source_digest,
                    task=task, created_at=row.created_at, history=[dict(v) for v in history],
                    similar=self.matching(space, row.customer_id, row.title, row.id),
                    allowed_actions=["read", "prepare_manual", "preview", "save_plan"] if space.status == "active" and task["status"] == "draft"
                    else ["read"])
        from task_center.opc.execution import execution_view
        execution_view(self,space,row,task,plan,result)
        from task_center.opc.delivery import delivery_view
        delivery_view(self,space,row,task,result)
        if plan:
            from task_center.opc.grants import grant_view
            grant_view(self,space,row,task,plan,result)
            auth=result["authorization"]
            if task["status"]=="in_progress" and task["ai_execution_confirmed"] and not auth["permitted"]:
                result["delivery_gaps"].append(dict(step="S6",code=auth["reason"],recovery="grant",filename=""))
        from task_center.opc.transfers import transfer_view
        transfer_view(self,space,row,result)
        from task_center.opc.decisions import cards
        result["decisions"] = cards(self, space, row, task, plan) if plan else []
        return result

    def detail(self, ident):
        space = self.home(active=False)
        return self.view(space, self.find(space, ident))

    def list_goals(self):
        from task_center.opc.models import Control
        space = self.home(active=False)
        customers = {item["id"]: item for item in self._customers(space)}
        t = Task.__table__.c
        result = self.db.execute(select(Goal.id, Goal.title, Goal.due_at, Goal.customer_id, t.status,
                                         t.blocked_reason, t.updated_at, Goal.created_at, Control.action.label("stopping"))
            .join(Task.__table__, t.id == Goal.task_id)
            .outerjoin(Control, (Control.waiting_key == Goal.id) & (Control.owner_id == Goal.owner_id))
            .where(Goal.space_id == space.id, Goal.owner_id == self.actor.id, t.project_id == space.project_id,
                   t.owner_team_id == space.team_id, t.customer_id == Goal.customer_id, t.created_by == self.actor.id,
                   t.type == "document", t.assignee_id == self.actor.id, t.acceptor_id == self.actor.id)
            .order_by(Goal.created_at.desc(), Goal.id))
        items = []
        for r in result:
            if r.customer_id not in customers:
                _invalid_mapping()
            if r.status in ("accepted", "cancelled"):
                group, step = "closed", "read"
            elif r.status == "pending_review":
                group, step = "review", "review"
            elif r.stopping or r.status == "paused" or r.blocked_reason:
                group, step = "waiting", "check_blocker"
            elif r.status == "draft":
                group, step = "active", "prepare_manual"
            else:
                group, step = "active", "continue"
            items.append(dict(id=r.id, title=r.title, due_at=r.due_at, status=r.status, group=group, impact=0,
                              waiting_since=r.updated_at or r.created_at,waiting_stop=bool(r.stopping),
                              blocker="等待原设备核实停机" if r.stopping else r.blocked_reason or "",
                              next=step if space.status == "active" else "read", customer=customers[r.customer_id]))
        actions = ["create_goal", "add_material"] if space.status == "active" else []
        from task_center.opc.decisions import inbox
        return dict(items=items, allowed_actions=actions, inbox=inbox(self.db, space, items))
