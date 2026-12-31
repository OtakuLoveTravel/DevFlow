"""由现有网页登录会话操作本人空间，所有权始终取自服务端身份。"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, UploadFile, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from task_center.core.database import get_db
from task_center.core.security import get_principal
from task_center.opc.service import SpaceService
from task_center.opc.goals import Goals
from task_center.opc.roles import Roles
from task_center.opc.plans import Plans
from task_center.opc.execution import Execution
from task_center.opc.delivery import Deliveries
from task_center.opc.transfers import Transfers
from task_center.core.errors import AppError


router = APIRouter(prefix="/api/v1/opc", tags=["一人公司"])


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class PilotChange(Payload):
    enabled: bool
    expected_version: int = Field(ge=0)


class Change(Payload):
    request_id: str = Field(min_length=1, max_length=128)


class CreateSpace(Change):
    name: str = Field(min_length=1, max_length=80)
    timezone: str = Field(min_length=1, max_length=64)


class Archive(Change):
    expected_version: int = Field(ge=1)


class AddCustomer(Change):
    name: str = Field(min_length=1, max_length=80)


def service(db=Depends(get_db), actor=Depends(get_principal)):
    return SpaceService(db, actor)


@router.get("/space")
def read_space(spaces=Depends(service)):
    return spaces.current()


@router.post("/spaces")
def create_space(data: CreateSpace, spaces=Depends(service)):
    return spaces.create(data.name, data.timezone, data.request_id)


@router.post("/spaces/{space_id}/customers")
def add_customer(space_id: str, data: AddCustomer, spaces=Depends(service)):
    return spaces.add_customer(space_id, data.name, data.request_id)


@router.post("/spaces/{space_id}/archive")
def archive_space(space_id: str, data: Archive, spaces=Depends(service)):
    return spaces.archive(space_id, data.expected_version, data.request_id)


@router.get("/pilots/{user_id}")
def read_pilot(user_id: str, spaces=Depends(service)):
    return spaces.pilot(user_id)


@router.put("/pilots/{user_id}")
def update_pilot(user_id: str, data: PilotChange, spaces=Depends(service)):
    return spaces.set_pilot(user_id, data.enabled, data.expected_version)


Key = Annotated[str, Field(min_length=1, max_length=160)]


class AddMaterial(Change):
    space_id: Key
    customer_id: Key
    name: Key
    content: str = Field(min_length=1, max_length=100000)


class Reference(Payload):
    id: Key
    version: int = Field(ge=1)
    location: str = Field(min_length=1, max_length=200)


class CreateGoal(Change):
    space_id: Key
    customer_id: Key | None = None
    customer_name: Key | None = None
    title: str = Field(min_length=1, max_length=300)
    due_at: str = Field(min_length=1, max_length=64)
    channel: Key
    source_id: Key
    entry: Literal["web", "assistant", "plugin"] = "web"
    confirm_new: bool = False
    materials: list[Reference] = Field(default_factory=list, max_length=20)
    criteria: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(
        default=["版本与来源可追溯", "检查表与回退说明一致", "回复只保存为草稿，不外发"], min_length=1, max_length=20)


def goals(db=Depends(get_db), actor=Depends(get_principal)):
    return Goals(db, actor)


@router.post("/materials")
def add_material(data: AddMaterial, svc=Depends(goals)):
    return svc.add_material(data)


@router.get("/materials")
def list_materials(customer_id: str, svc=Depends(goals)):
    return svc.materials(customer_id)


@router.get("/materials/{material_id}")
def material_detail(material_id: str, customer_id: str, svc=Depends(goals)):
    return svc.materials(customer_id, material_id)


@router.post("/goals")
def create_goal(data: CreateGoal, svc=Depends(goals)):
    return svc.create_goal(data)


@router.get("/goals")
def list_goals(svc=Depends(goals)):
    return svc.list_goals()


@router.get("/goals/{goal_id}")
def get_goal(goal_id: str, svc=Depends(goals)):
    return svc.detail(goal_id)


WorkingTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class ReviseRole(Archive):
    enabled: bool | None = None
    skill_version: int | None = Field(default=None, ge=1, le=2)
    profile: Literal["manual", "codex"] | None = None
    limit_minutes: int | None = Field(default=None, ge=1, le=180)
    work_start: WorkingTime | None = None
    work_end: WorkingTime | None = None
    max_minutes: int | None = Field(default=None, ge=1, le=720)
    template: Literal["G17"] | None = None
    planner: Literal["template", "server"] | None = None
    ceiling: Literal["suggest", "fixed", "bounded"] | None = None
    model_ref: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    planning_tokens: int | None = Field(default=None, ge=1, le=100000)


class Sample(Payload):
    template: Literal["G17"]


def roles(db=Depends(get_db), actor=Depends(get_principal)):
    return Roles(db, actor)


@router.get("/roles")
def profiles(svc=Depends(roles)):
    return svc.profiles()


@router.put("/roles/{role}")
def revise_role(role: str, data: ReviseRole, svc=Depends(roles)):
    return svc.revise(role, data)


@router.get("/roles/{role}/history")
def role_history(role: str, svc=Depends(roles)):
    return dict(items=svc.revisions(svc.home(active=False), role))


@router.post("/roles/sample")
def sample_roles(data: Sample, svc=Depends(roles)):
    return svc.sample(data.template)


class Preview(Payload):
    expected_version: int = Field(ge=1)
    nodes: list[dict] | None = Field(default=None, max_length=24)
    proposal_id: Key | None = None


class SavePlan(Archive):
    proposal_id: Key | None = None
    scope_reviewed: bool = False
    previous_version: int = Field(ge=0)
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    nodes: list[dict] = Field(min_length=1, max_length=24)
    reason: str = Field(min_length=1, max_length=500)


def plans(db=Depends(get_db), actor=Depends(get_principal)):
    return Plans(db, actor)


@router.post("/goals/{goal_id}/preview")
def preview(goal_id: str, data: Preview, svc=Depends(plans)):
    return svc.preview(goal_id, data)


@router.post("/goals/{goal_id}/plans")
def save_plan(goal_id: str, data: SavePlan, svc=Depends(plans)):
    return svc.store_plan(goal_id, data)


@router.get("/goals/{goal_id}/plans")
def plan_history(goal_id: str, svc=Depends(plans)):
    return svc.history(goal_id)


class Operation(Archive):
    task_version: int = Field(ge=1)
    plan_version: int = Field(ge=1)


class ReplaceSources(Operation):
    materials: list[Reference] = Field(min_length=1,max_length=20)


class OnAttempt(Operation):
    attempt_id: Key
    input_digest: str = Field(pattern="^[a-f0-9]{64}$")


class Verdict(Payload):
    passed: bool
    evidence: str = Field(min_length=1,max_length=1200)


class Report(OnAttempt):
    summary: str = Field(min_length=1,max_length=8000)
    version_from: str | None = Field(default=None,min_length=1,max_length=64)
    version_to: str | None = Field(default=None,min_length=1,max_length=64)
    verdicts: dict[str,Verdict] | None = Field(default=None,max_length=20)


class Verify(OnAttempt):
    decision: Literal["pass","return"]
    opinion: str = Field(min_length=1,max_length=2000)


class FileMeta(Operation):
    attempt_id: Key
    customer_id: Key
    kind: Literal["checklist","rollback","reply_draft","document"]


def execution(db=Depends(get_db), actor=Depends(get_principal)):
    return Execution(db,actor)


@router.post("/goals/{goal_id}/publish")
def publish_goal(goal_id:str, data:Operation, svc=Depends(execution)):
    return svc.publish(goal_id,data)


@router.post("/goals/{goal_id}/sources")
def change_sources(goal_id:str, data:ReplaceSources, svc=Depends(execution)):
    return svc.sources(goal_id,data)


@router.post("/goals/{goal_id}/steps/{code}/start")
def start_step(goal_id:str, code:str, data:Operation, svc=Depends(execution)):
    return svc.start(goal_id,code,data)


@router.post("/goals/{goal_id}/steps/{code}/report")
def report_step(goal_id:str, code:str, data:Report, svc=Depends(execution)):
    return svc.report(goal_id,code,data)


@router.post("/goals/{goal_id}/steps/{code}/verify")
def verify_step(goal_id:str, code:str, data:Verify, svc=Depends(execution)):
    return svc.verify(goal_id,code,data)


@router.post("/goals/{goal_id}/steps/{code}/files")
async def step_file(goal_id:str, code:str, file:UploadFile, meta:str=Form(...), svc=Depends(execution)):
    try:
        data=FileMeta.model_validate_json(meta)
    except ValidationError as exc:
        raise AppError("VALIDATION_ERROR","请核对文件所属步骤、客户和版本",422) from exc
    return await svc.upload(goal_id,code,data,file)


@router.get("/goals/{goal_id}/files/{file_id}")
def download_step_file(goal_id:str,file_id:str,svc=Depends(execution)):
    path,info=svc.download(goal_id,file_id)
    return FileResponse(path,media_type=info["content_type"],filename=info["filename"],
                        headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})


class Submit(Operation):
    manifest_id: Key
    summary: str = Field(min_length=1,max_length=5000)


class DecideDelivery(Operation):
    delivery_id: Key
    delivery_version: int = Field(ge=1)
    round: int = Field(ge=1)
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    decision: Literal["accept","reject"]
    confirmed: bool
    criteria: list[Key] = Field(min_length=1,max_length=20)
    opinion: str = Field(min_length=1,max_length=2000)


def deliveries(db=Depends(get_db), actor=Depends(get_principal)):
    return Deliveries(db,actor)


@router.post("/goals/{goal_id}/submit")
def submit_delivery(goal_id:str, data:Submit, svc=Depends(deliveries)):
    return svc.submit(goal_id,data)


@router.post("/goals/{goal_id}/review")
def decide_delivery(goal_id:str, data:DecideDelivery, svc=Depends(deliveries)):
    return svc.review(goal_id,data)


@router.get("/business")
def business(svc=Depends(deliveries)):
    return svc.business()


class ShareFields(Archive):
    project_id: Key
    team_id: Key
    fields: list[Literal["title","acceptance_criteria","due_date"]] = Field(min_length=1,max_length=3)


class ConfirmTransfer(Archive):
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    confirmed: bool


def transfers(db=Depends(get_db), actor=Depends(get_principal)):
    return Transfers(db,actor)


@router.get("/goals/{goal_id}/transfer-targets")
def transfer_targets(goal_id:str,svc=Depends(transfers)):
    return svc.targets(goal_id)


@router.post("/goals/{goal_id}/transfers/preview")
def preview_transfer(goal_id:str,data:ShareFields,svc=Depends(transfers)):
    return svc.preview_transfer(goal_id,data)


@router.post("/goals/{goal_id}/transfers/{transfer_id}/{action}")
def confirm_transfer(goal_id:str,transfer_id:str,action:Literal["confirm","cancel"],
                     data:ConfirmTransfer,svc=Depends(transfers)):
    return svc.decide(goal_id,transfer_id,action,data)


class PlanDecision(Archive):
    consent: bool
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")


def planner(db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.planning import Planning
    return Planning(db,actor)


@router.get("/goals/{goal_id}/planning")
def planning_details(goal_id: str, svc=Depends(planner)):
    return svc.details(goal_id)


@router.post("/goals/{goal_id}/planning")
def plan_with_consent(goal_id: str, data: PlanDecision, svc=Depends(planner)):
    return svc.request(goal_id,data)


@router.get("/goals/{goal_id}/planning/checks")
def check_details(goal_id: str, svc=Depends(planner)):
    return svc.details(goal_id, checks=True)


@router.post("/goals/{goal_id}/planning/checks")
def check_with_consent(goal_id: str, data: PlanDecision, svc=Depends(planner)):
    return svc.request(goal_id, data, checks=True)


Digest = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class PlanApproval(Operation):
    confirmed: bool
    plan_digest: Digest


class Choice(Operation):
    devices: list[Key] = Field(min_length=1,max_length=8)
    level: Literal["fixed", "bounded"]
    reorder: bool = False
    extra_check: bool = False
    quality_rework: bool = False
    alternate_writer: int | None = Field(default=None, ge=1)
    max_minutes: int = Field(ge=1,le=720)
    max_attempts: int = Field(ge=1,le=12)
    expires_at: str = Field(min_length=1,max_length=64)


class Authorize(Choice):
    fingerprint: Digest
    grant_version: int = Field(ge=1)
    confirm_scope: bool
    confirm_task: bool


class Revoke(Operation):
    grant_version: int = Field(ge=0)
    reason: str = Field(min_length=1,max_length=500)


def grants(db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.grants import Grants
    return Grants(db,actor)


@router.post("/goals/{goal_id}/approve-plan")
def approve_plan(goal_id:str,data:PlanApproval,svc=Depends(grants)):
    return svc.approve(goal_id,data)


@router.post("/goals/{goal_id}/authorization-preview")
def preview_authorization(goal_id:str,data:Choice,svc=Depends(grants)):
    return svc.preview_grant(goal_id,data)


@router.post("/goals/{goal_id}/authorize")
def authorize(goal_id:str,data:Authorize,svc=Depends(grants)):
    return svc.authorize(goal_id,data)


@router.post("/goals/{goal_id}/revoke")
def revoke(goal_id:str,data:Revoke,svc=Depends(grants)):
    return svc.revoke(goal_id,data)


@router.get("/goals/{goal_id}/events")
def event_progress(goal_id:str,svc=Depends(goals)):
    from task_center.opc.events import progress
    space=svc.home(active=False)
    goal=svc.find(space,goal_id)
    svc.task(space,goal)
    return progress(svc.db,goal)


class Pin(Operation):
    pinned: bool


def queue(db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.opc.schedule import Queue
    return Queue(db,actor)


@router.get("/goals/{goal_id}/queue")
def queue_state(goal_id:str,svc=Depends(queue)):
    return svc.state(goal_id)


@router.post("/goals/{goal_id}/pin")
def pin_goal(goal_id:str,data:Pin,svc=Depends(queue)):
    return svc.pin(goal_id,data)


class Connection(Archive):
    confirmed: bool
    name: str = Field(min_length=1,max_length=80)
    mode: Literal["read","draft","execute"]
    expires_in_days: int = Field(ge=1,le=30)
    material_ids: list[Key] = Field(default_factory=list,max_length=100)


def connections(db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.opc.connections import Connections
    return Connections(db,actor)


@router.get("/spaces/{space_id}/connections")
def my_connections(space_id:str,svc=Depends(connections)):
    return svc.listing(space_id)


@router.post("/spaces/{space_id}/connections")
def create_connection(space_id:str,data:Connection,response:Response,svc=Depends(connections)):
    response.headers["Cache-Control"]="no-store"
    return svc.create(space_id,data)


@router.post("/spaces/{space_id}/connections/{connection_id}/revoke")
def revoke_connection(space_id:str,connection_id:str,data:Archive,svc=Depends(connections)):
    return svc.revoke(space_id,connection_id,data)


def decisions(db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.decisions import Decisions
    return Decisions(db, actor)


@router.get("/decisions")
def decision_inbox(svc=Depends(decisions)):
    return svc.list_goals()["inbox"]


@router.get("/decisions/{decision_id}")
def decision_card(decision_id: str, svc=Depends(decisions)):
    return svc.detail_card(decision_id)


@router.post("/decisions/{decision_id}/read")
def mark_decision_read(decision_id: str, data: Archive, svc=Depends(decisions)):
    return svc.read(decision_id, data)


class DecisionOption(Payload):
    expected_version: int = Field(ge=1)
    goal_version: int = Field(ge=1)
    plan_version: int = Field(ge=1)
    task_version: int = Field(ge=1)
    scope_digest: str = Field(pattern="^[0-9a-f]{64}$")
    quote_digest: str = Field(pattern="^[0-9a-f]{64}$")
    fact_digest: str = Field(pattern="^[0-9a-f]{64}$")
    option: Literal["evidence", "generic", "change", "pause", "manual"]
    materials: list[Reference] = Field(default_factory=list, max_length=20)


class Answer(DecisionOption, Change):
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")
    confirmed: bool


def resolutions(db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.resolutions import Resolutions
    return Resolutions(db, actor)


@router.post("/decisions/{decision_id}/preview")
def preview_answer(decision_id: str, data: DecisionOption, svc=Depends(resolutions)):
    return svc.preview_answer(decision_id, data)


@router.post("/decisions/{decision_id}/resolve")
def resolve_decision(decision_id: str, data: Answer, svc=Depends(resolutions)):
    return svc.resolve_decision(decision_id, data)


class Reconsider(Operation):
    reason: Literal["customer", "recipient", "sources", "directory", "criteria", "deadline", "budget", "permissions"]
    confirmed: bool


@router.post("/goals/{goal_id}/reconsider")
def reconsider_scope(goal_id: str, data: Reconsider, db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.autonomy import Autonomy
    return Autonomy(db, actor).reconsider(goal_id, data)


Currency = Literal["CNY","USD","EUR","HKD","JPY","GBP"]
Money = Annotated[int,Field(ge=0,le=100000000000)]
BillReference = Annotated[str,Field(min_length=1,max_length=96,pattern=r"^[A-Za-z0-9_.-]+$")]


class BudgetUpdate(Archive):
    task_version: int = Field(ge=1)
    confirmed: bool
    mode: Literal["strict","package"]
    currency: Currency
    max_micros: Money | None = None
    planning: Money | None = None
    execution: Money | None = None
    review: Money | None = None


class Bill(Change):
    ledger_version: int = Field(ge=0)
    confirmed: bool
    call_id: Key
    source: Literal["provider","runner"]
    currency: Currency
    reference: BillReference
    sequence: int = Field(ge=1,le=2147483647)
    kind: Literal["increment","cumulative","reverse"]
    micros: Money | None = None
    reverses: BillReference | None = None
    final: bool


def budgets(db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.opc.budget import Budgets
    return Budgets(db,actor)


@router.get("/goals/{goal_id}/budget")
def goal_budget(goal_id: str,svc=Depends(budgets)):
    return svc.view_budget(goal_id)


@router.post("/goals/{goal_id}/budget")
def update_budget(goal_id: str,data: BudgetUpdate,svc=Depends(budgets)):
    return svc.revise_budget(goal_id,data)


@router.post("/goals/{goal_id}/bills")
def settle_bill(goal_id: str,data: Bill,svc=Depends(budgets)):
    return svc.record_bill(goal_id,data)


class ControlRequest(Operation):
    action: Literal["pause","resume","takeover","cancel"]
    confirmed: bool
    reason: str = Field(min_length=1,max_length=500)


@router.get("/goals/{goal_id}/control")
def goal_control(goal_id: str, db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.controls import Controls
    return Controls(db, actor).status(goal_id)


@router.post("/goals/{goal_id}/control")
def control_goal(goal_id: str, data: ControlRequest, db=Depends(get_db), actor=Depends(get_principal)):
    from task_center.opc.controls import Controls
    return Controls(db, actor).control(goal_id, data)


class LimitChange(Change):
    expected_version: int = Field(ge=0)
    channel: Literal["adjustments","dispatch"]
    paused: bool
    fingerprint: str = Field(pattern="^[a-f0-9]{64}$")
    confirmed: bool


def oversight(db=Depends(get_db),actor=Depends(get_principal)):
    from task_center.opc.oversight import Oversight
    return Oversight(db,actor)


@router.get("/spaces/{space_id}/operations")
def operation_overview(space_id:str,response:Response,svc=Depends(oversight)):
    response.headers["Cache-Control"]="no-store"
    return svc.overview(space_id)


@router.get("/spaces/{space_id}/operations/audit/{number}")
def operation_history(space_id:str,number:str,response:Response,svc=Depends(oversight)):
    response.headers["Cache-Control"]="no-store"
    return svc.audit(space_id,number)


@router.post("/spaces/{space_id}/operations/limits")
def operation_limits(space_id:str,data:LimitChange,svc=Depends(oversight)):
    return svc.restrict(space_id,data)
