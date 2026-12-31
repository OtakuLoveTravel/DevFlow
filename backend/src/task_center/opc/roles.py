"""岗位没有账号。工具、输入与输出由内置技能定义，空间只保存受限的选择。"""
from copy import deepcopy

from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.models import now, uid
from task_center.opc.goals import Goals, missing
from task_center.opc.models import RoleRevision
from task_center.opc.service import _version
from task_center.opc import receivers


TEMPLATES = {
    "manager": dict(name="总经理", read=["goal", "approved_summaries", "run_status", "output_index"],
                    write=[], tools=["propose", "summarize"], output="manifest",
                    skill="opc.coordinate", limit_minutes=10),
    "checker": dict(name="资料核对员", read=["sources"], write=[], tools=["read_source", "cite"],
                    output="version_table", skill="opc.sources", limit_minutes=15),
    "writer": dict(name="文档员", read=["checked_facts", "template", "predecessors"],
                   write=["attempt_outputs"], tools=["read_input", "write_output"],
                   output="editable_files", skill="opc.documents", limit_minutes=30),
    "reviewer": dict(name="复核员", read=["outputs", "criteria", "necessary_sources"], write=[],
                     tools=["read_input", "compare"], output="criterion_report",
                     skill="opc.review", limit_minutes=15),
}
DEFAULT_POLICY = dict(template="G17", planner="template", ceiling="suggest", work_start="09:00",
                      work_end="18:00", max_minutes=120, planning_tokens=24000, recipient=None)


def initial(key):
    if key not in TEMPLATES:
        missing()
    item = dict(key=key, version=1, skill_version=1, task_types=["document"], enabled=True,
                fresh_session=True, profile="manual", credential_ref=None, fallback="owner", evidence_index=False,
                conditions=["owner_confirmed"], **deepcopy(TEMPLATES[key]))
    if key == "manager":
        item["policy"] = dict(DEFAULT_POLICY)
    return item


def enforce(role, *, read=(), write=(), tools=(), fresh_session=True):
    key = role["key"]
    config = TEMPLATES[key]
    if not role["enabled"]:
        raise AppError("ROLE_DISABLED", role["name"]+"已停用，请选择本人办理或恢复岗位", 409)
    if (not fresh_session or not set(read) <= set(config["read"]) or not set(write) <= set(config["write"])
            or not set(tools) <= set(config["tools"])):
        raise AppError("ROLE_SCOPE", "超出该岗位的材料、工具或写入范围", 403)


def disclosure(roles):
    if roles["reviewer"]["profile"] == roles["writer"]["profile"] == "codex":
        return "same_model_profile"
    return "owner_review"


class Roles(Goals):
    def revisions(self, space, key):
        default = initial(key)
        saved = list(self.db.scalars(select(RoleRevision.config).filter_by(space_id=space.id, role=key)
                                     .order_by(RoleRevision.version.desc())))
        return saved or [default]

    def current_role(self, space, key):
        return self.revisions(space, key)[0]

    def resolve(self, space, key, version=None):
        history = self.revisions(space, key)
        # 即使引用旧计划，实时停用仍优先。能力与技能版本取当时批准的记录。
        enforce(history[0])
        if version is None:
            return history[0]
        selected = next((item for item in history if item["version"] == version), None)
        if selected is None:
            raise AppError("ROLE_VERSION", "找不到岗位版本", 409)
        enforce(selected)
        return selected

    def profiles(self):
        space = self.home(active=False)
        rows = {k:self.current_role(space, k) for k in TEMPLATES}
        return dict(items=list(rows.values()), policy={**DEFAULT_POLICY, **rows["manager"]["policy"]},
                    planner_options=receivers.options(self.db), review_disclosure=disclosure(rows),
                    allowed_actions=["sample", "history", "revise"] if space.status == "active" else ["history"])

    def _snapshot(self, space, role):
        rev = RoleRevision(id=uid(), space_id=space.id, role=role["key"], version=role["version"],
                           config=role, created_at=now(), created_by=self.actor.id)
        self.db.add(rev)
        return rev

    def revise(self, key, data):
        with self._transaction():
            space = self.home()
            changes = data.model_dump(exclude={"expected_version", "request_id"}, exclude_unset=True)
            if not changes or any(v is None for v in changes.values()):
                raise AppError("VALIDATION_ERROR", "请填写要调整的岗位配置")
            receipt = self._receipt("role", data.request_id, space.id, key, data.expected_version, changes)
            if receipt.result_id:
                row = self.db.scalar(select(RoleRevision).filter_by(id=receipt.result_id, space_id=space.id, role=key))
                if not row:
                    missing()
                return row.config
            old = self.current_role(space, key)
            _version(old["version"], data.expected_version)
            cfg = deepcopy(old)
            if key == "manager":
                policy = cfg["policy"] = {**DEFAULT_POLICY, **cfg["policy"]}
                planner = changes.pop("planner", policy["planner"])
                ident = changes.pop("model_ref", "")
                if planner == "template" and ident:
                    raise AppError("VALIDATION_ERROR", "模板规划无需选择接收方")
                if planner == "server" and (ident or policy["planner"] != planner):
                    policy["recipient"] = receivers.chosen(self.db, ident)
                elif planner == "template":
                    policy["recipient"] = None
                policy["planner"] = planner
            for field, value in changes.items():
                if field in ("enabled", "skill_version", "limit_minutes", "profile"):
                    cfg[field] = value
                elif key == "manager" and field in ("work_start", "work_end", "max_minutes", "template", "planning_tokens", "ceiling"):
                    cfg["policy"][field] = value
                else:
                    raise AppError("VALIDATION_ERROR", "该设置不属于此岗位")
            if key == "manager" and cfg["policy"]["work_start"] >= cfg["policy"]["work_end"]:
                raise AppError("VALIDATION_ERROR", "请填写同一天内的起止时段")
            use_device = cfg["profile"] == "codex"
            cfg.update(version=old["version"]+1, evidence_index=cfg["skill_version"] == 2,
                       credential_ref="subscription:owner" if use_device else None,
                       conditions=["plan_approved", "device_authorized", "capacity"] if use_device else ["owner_confirmed"])
            if old["version"] == 1:
                self._snapshot(space, old)
            saved = self._snapshot(space, cfg)
            self._save(receipt, space.id, saved.id)
            return cfg

    def sample(self, template):
        # 固定合成内容。无需列出客户、加载实际资料、读取模型配置或联系执行设备。
        self.home()
        return dict(template=template, recipient="local", external_calls=0, roles=list(TEMPLATES),
                    denied=["business_write", "send", "final_accept"],
                    report="合成订单 G17 有两份不同的起始版本记录。请确认版本，可先准备不含版本的检查表骨架。")
