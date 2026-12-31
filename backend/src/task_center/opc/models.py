from sqlalchemy import BigInteger, Boolean, CheckConstraint, Column, ForeignKey, Integer, JSON, String, Text, UniqueConstraint

from task_center.core.database import Base


class Pilot(Base):
    __tablename__ = "opc_pilots"
    user_id = Column(String, ForeignKey("users.id"), primary_key=True)
    enabled = Column(Boolean, nullable=False, default=False, server_default="0")
    version = Column(Integer, nullable=False)
    changed_by = Column(String, ForeignKey("users.id"), nullable=False)
    changed_at = Column(String, nullable=False)


class Space(Base):
    __tablename__ = "opc_spaces"
    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_opc_space_status"),
        CheckConstraint("project_id = 'opc:p:' || id", name="ck_opc_space_project"),
        CheckConstraint("team_id = 'opc:t:' || id", name="ck_opc_space_team"),
    )
    id = Column(String, primary_key=True)
    owner_id = Column(String, ForeignKey("users.id"), unique=True, nullable=False)
    name = Column(String, nullable=False)
    timezone = Column(String, nullable=False)
    status = Column(String, nullable=False)
    project_id = Column(String, ForeignKey("projects.id"), unique=True, nullable=False)
    team_id = Column(String, ForeignKey("teams.id"), unique=True, nullable=False)
    version = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)
    archived_at = Column(String)


class SpaceCustomer(Base):
    __tablename__ = "opc_customers"
    __table_args__ = (
        CheckConstraint("substr(id,1,length(space_id)+7) = 'opc:c:' || space_id || ':'",
                        name="ck_opc_customer_space"),
    )
    id = Column(String, ForeignKey("customers.id"), primary_key=True)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False, index=True)
    name = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class Receipt(Base):
    __tablename__ = "opc_receipts"
    __table_args__ = (UniqueConstraint("actor_id", "operation", "request_id", name="uq_opc_request"),)
    id = Column(String, primary_key=True)
    actor_id = Column(String, ForeignKey("users.id"), nullable=False)
    operation = Column(String, nullable=False)
    request_id = Column(String, nullable=False)
    fingerprint = Column(String, nullable=False)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False)
    result_id = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class Material(Base):
    __tablename__ = "opc_materials"
    __table_args__ = (UniqueConstraint("space_id", "customer_id", "name", "version", name="uq_material_version"),)
    id = Column(String, primary_key=True)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False)
    customer_id = Column(String, ForeignKey("opc_customers.id"), nullable=False)
    name = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    sha256 = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(String, nullable=False)


class Goal(Base):
    __tablename__ = "opc_goals"
    __table_args__ = (UniqueConstraint("space_id", "channel", "source_id", name="uq_goal_source"),)
    id = Column(String, primary_key=True)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False)
    customer_id = Column(String, ForeignKey("opc_customers.id"), nullable=False)
    task_id = Column(String, ForeignKey("tasks.id"), unique=True, nullable=False)
    title = Column(String, nullable=False)
    due_at = Column(String, nullable=False)
    criteria = Column(JSON, nullable=False)
    materials = Column(JSON, nullable=False)
    channel = Column(String, nullable=False)
    source_id = Column(String, nullable=False)
    source_digest = Column(String, nullable=False)
    manager_version = Column(Integer, nullable=False, default=1, server_default="1")
    version = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)


class RoleRevision(Base):
    __tablename__ = "opc_role_revisions"
    __table_args__ = (UniqueConstraint("space_id", "role", "version", name="uq_opc_role_revision"),)
    id = Column(String, primary_key=True)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False)
    role = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    config = Column(JSON, nullable=False)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)


class Plan(Base):
    __tablename__ = "opc_plans"
    __table_args__ = (UniqueConstraint("goal_id", "version", name="uq_opc_plan_version"),)
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    previous_id = Column(String, ForeignKey("opc_plans.id"))
    version = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    snapshot = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class Step(Base):
    __tablename__ = "opc_steps"
    __table_args__ = (UniqueConstraint("plan_id", "code", name="uq_opc_step_code"),)
    id = Column(String, primary_key=True)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    code = Column(String, nullable=False)
    definition = Column(JSON, nullable=False)


class Attempt(Base):
    __tablename__ = "opc_attempts"
    __table_args__ = (UniqueConstraint("goal_id", "code", "generation", name="uq_opc_attempt"),)
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    code = Column(String, nullable=False)
    generation = Column(Integer, nullable=False)
    mode = Column(String, nullable=False)
    state = Column(String, nullable=False)
    inputs = Column(JSON, nullable=False)
    input_digest = Column(String, nullable=False)
    result = Column(JSON, nullable=False, default=dict)
    opinion = Column(String, nullable=False, default="")
    started_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class Output(Base):
    __tablename__ = "opc_outputs"
    __table_args__ = (UniqueConstraint("attempt_id", "kind", name="uq_opc_output"),)
    id = Column(String, primary_key=True)
    attempt_id = Column(String, ForeignKey("opc_attempts.id"), nullable=False)
    file_id = Column(String, ForeignKey("files.id"), unique=True, nullable=False)
    customer_id = Column(String, ForeignKey("opc_customers.id"), nullable=False)
    kind = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    sha256 = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class Submission(Base):
    __tablename__ = "opc_submissions"
    __table_args__ = (UniqueConstraint("goal_id", "round", name="uq_opc_submission_round"),)
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    attempt_id = Column(String, ForeignKey("opc_attempts.id"), unique=True, nullable=False)
    delivery_id = Column(String, ForeignKey("deliveries.id"), unique=True, nullable=False)
    delivery_version = Column(Integer, nullable=False)
    round = Column(Integer, nullable=False)
    fingerprint = Column(String, nullable=False)
    snapshot = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)
    decision = Column(String)
    criteria = Column(JSON)
    opinion = Column(Text)
    decided_at = Column(String)


class Transfer(Base):
    __tablename__ = "opc_transfers"
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), index=True, nullable=False)
    goal_version = Column(Integer, nullable=False)
    version = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    packet = Column(JSON, nullable=False)
    fingerprint = Column(String, nullable=False)
    draft_number = Column(String, unique=True)
    operator_id = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)
    decided_at = Column(String)


class PlanningCall(Base):
    __tablename__ = "opc_planning_calls"
    __table_args__ = (UniqueConstraint("goal_id", "fingerprint", "consent", name="uq_opc_planning_scope"),)
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    actor_id = Column(String, ForeignKey("users.id"), nullable=False)
    fingerprint = Column(String, nullable=False)
    consent = Column(Boolean, nullable=False)
    packet = Column(JSON, nullable=False)
    status = Column(String, nullable=False)
    calls = Column(Integer, nullable=False, default=0)
    usage = Column(JSON, nullable=False, default=list)
    result = Column(JSON, nullable=False, default=dict)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)


class PlanningGap(Base):
    __tablename__ = "opc_planning_gaps"
    __table_args__ = (UniqueConstraint("goal_id", "fact_digest", name="uq_opc_planning_gap"),)
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    fact_digest = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class Grant(Base):
    __tablename__ = "opc_grants"
    __table_args__ = (
        UniqueConstraint("goal_id", "version", name="uq_opc_grant_version"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    task_id = Column(String, ForeignKey("tasks.id"), nullable=False)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    version = Column(Integer, nullable=False)
    action = Column(String, nullable=False)
    snapshot = Column(JSON, nullable=False)
    fingerprint = Column(String, nullable=False)
    created_by = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)


class BusinessEvent(Base):
    __tablename__ = "opc_events"
    __table_args__ = (
        UniqueConstraint("goal_id", "event_key", name="uq_opc_event_key"),
        UniqueConstraint("goal_id", "sequence", name="uq_opc_sequence"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    sequence = Column(Integer, nullable=False)
    event_key = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    goal_version = Column(Integer, nullable=False)
    grant_version = Column(Integer, nullable=False)
    due_at = Column(String, nullable=False, index=True)
    created_at = Column(String, nullable=False)
    processed_at = Column(String)
    result = Column(String)


class Wake(Base):
    __tablename__ = "opc_cursors"
    __table_args__ = (
        UniqueConstraint("goal_id", name="uq_opc_cursor"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    sequence = Column(Integer, nullable=False)
    state = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    ready = Column(JSON, nullable=False)
    proof = Column(JSON, nullable=False)
    checked_at = Column(String, nullable=False)
    next_at = Column(String, index=True)


class Reservation(Base):
    __tablename__ = "opc_reservations"
    __table_args__ = (
        UniqueConstraint("goal_id", "ordinal", name="uq_opc_reservation_order"),
        UniqueConstraint("slot_goal", name="uq_opc_slot_goal"),
        UniqueConstraint("slot_device", name="uq_opc_slot_device"),
        UniqueConstraint("attempt_id", name="uq_opc_run_attempt"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    task_id = Column(String, ForeignKey("tasks.id"), nullable=False)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    grant_id = Column(String, ForeignKey("opc_grants.id"), nullable=False)
    device_id = Column(String, ForeignKey("agent_devices.id"), nullable=False)
    slot_goal = Column(String)
    slot_device = Column(String)
    attempt_id = Column(String, ForeignKey("opc_attempts.id"))
    code = Column(String, nullable=False)
    input_digest = Column(String, nullable=False)
    status = Column(String, nullable=False)
    ordinal = Column(Integer, nullable=False)
    retry_index = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)
    started_at = Column(String)
    ended_at = Column(String)
    failure = Column(String)
    retry_at = Column(String)
    elapsed = Column(Integer, nullable=False)
    goal_version = Column(Integer, nullable=False)
    task_version = Column(Integer, nullable=False)


class QueueItem(Base):
    __tablename__ = "opc_queue"
    __table_args__ = (
        UniqueConstraint("goal_id", name="uq_opc_queue"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False)
    pinned = Column(Boolean, nullable=False)
    reason = Column(String, nullable=False)
    waiting_since = Column(String, nullable=False)
    next_at = Column(String)


class StepLease(Base):
    __tablename__ = "opc_step_leases"
    __table_args__ = (
        UniqueConstraint("reservation_id", name="uq_opc_lease_reservation"),
        UniqueConstraint("attempt_id", name="uq_opc_lease_attempt"),
        UniqueConstraint("task_id", "epoch", name="uq_opc_lease_epoch"),
    )
    id = Column(String, primary_key=True)
    reservation_id = Column(String, ForeignKey("opc_reservations.id"), nullable=False)
    attempt_id = Column(String, ForeignKey("opc_attempts.id"), nullable=False)
    task_id = Column(String, ForeignKey("tasks.id"), nullable=False, index=True)
    lease_id = Column(String, ForeignKey("task_leases.id"), nullable=False)
    credential_id = Column(String, ForeignKey("agent_credentials.id"), nullable=False)
    device_id = Column(String, ForeignKey("agent_devices.id"), nullable=False)
    epoch = Column(Integer, nullable=False)
    lease_version = Column(Integer, nullable=False)
    grant_version = Column(Integer, nullable=False)
    goal_version = Column(Integer, nullable=False)
    task_version = Column(Integer, nullable=False)
    plan_version = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False)
    input_digest = Column(String, nullable=False)
    status = Column(String, nullable=False, index=True)
    created_at = Column(String, nullable=False)
    expires_at = Column(String, nullable=False)
    timeout_at = Column(String, nullable=False)
    receipt = Column(JSON)
    stopped_at = Column(String)
    stop = Column(JSON)


class StepDenial(Base):
    __tablename__ = "opc_step_denials"
    __table_args__ = (
        UniqueConstraint("execution_id", "operation", "request_digest", name="uq_opc_denial"),
    )
    id = Column(String, primary_key=True)
    execution_id = Column(String, ForeignKey("opc_step_leases.id"), nullable=False, index=True)
    operation = Column(String, nullable=False)
    request_digest = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    created_at = Column(String, nullable=False)


class Checkpoint(Base):
    __tablename__ = "opc_checkpoints"
    __table_args__ = (
        UniqueConstraint("attempt_id", name="uq_opc_checkpoint_attempt"),
    )
    id = Column(String, primary_key=True)
    attempt_id = Column(String, ForeignKey("opc_attempts.id"), nullable=False)
    round = Column(Integer, nullable=False)
    proof = Column(JSON, nullable=False)
    observed_at = Column(String, nullable=False)


class Decision(Base):
    __tablename__ = "opc_decisions"
    __table_args__ = (
        UniqueConstraint("goal_id", "active_key", name="uq_opc_decision_open"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    kind = Column(String, nullable=False)
    fact_digest = Column(String, nullable=False)
    active_key = Column(String)
    context = Column(JSON, nullable=False)
    state = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)
    closed_at = Column(String)


class DecisionStep(Base):
    __tablename__ = "opc_decision_steps"
    __table_args__ = (
        UniqueConstraint("decision_id", "step_id", name="uq_opc_decision_step"),
    )
    id = Column(String, primary_key=True)
    decision_id = Column(String, ForeignKey("opc_decisions.id"), nullable=False, index=True)
    step_id = Column(String, ForeignKey("opc_steps.id"), nullable=False)
    impact = Column(String, nullable=False)


class DecisionNotice(Base):
    __tablename__ = "opc_decision_notices"
    __table_args__ = (
        UniqueConstraint("decision_id", name="uq_opc_decision_notice"),
    )
    id = Column(String, primary_key=True)
    decision_id = Column(String, ForeignKey("opc_decisions.id"), nullable=False)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(String, nullable=False)
    read_at = Column(String)


class DecisionAnswer(Base):
    __tablename__ = "opc_answers"
    __table_args__ = (
        UniqueConstraint("decision_id", "revision", name="uq_opc_answer_version"),
    )
    id = Column(String, primary_key=True)
    decision_id = Column(String, ForeignKey("opc_decisions.id"), nullable=False, index=True)
    revision = Column(Integer, nullable=False)
    actor_id = Column(String, ForeignKey("users.id"), nullable=False)
    option = Column(String, nullable=False)
    preview = Column(JSON, nullable=False)
    reply = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class Adjustment(Base):
    __tablename__ = "opc_adjustments"
    __table_args__ = (
        UniqueConstraint("goal_id", "event_key", name="uq_opc_adjustment_event"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    event_key = Column(String, nullable=False)
    grant_id = Column(String, ForeignKey("opc_grants.id"), index=True)
    before_id = Column(String, ForeignKey("opc_plans.id"))
    after_id = Column(String, ForeignKey("opc_plans.id"))
    source = Column(String, nullable=False)
    outcome = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    details = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class BudgetPolicy(Base):
    __tablename__ = "opc_budget_policies"
    __table_args__ = (
        UniqueConstraint("goal_id", "version", name="uq_opc_budget_revision"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    settings = Column(JSON, nullable=False)
    actor_id = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)


class CostCall(Base):
    __tablename__ = "opc_cost_calls"
    __table_args__ = (
        UniqueConstraint("goal_id", "call_key", name="uq_opc_cost_call"),
        UniqueConstraint("reservation_id", name="uq_opc_cost_reservation"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    reservation_id = Column(String, ForeignKey("opc_reservations.id"))
    planning_id = Column(String, ForeignKey("opc_planning_calls.id"))
    call_key = Column(String, nullable=False)
    source = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    code = Column(String, nullable=False)
    retry = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    policy_version = Column(Integer, nullable=False)
    currency = Column(String, nullable=False)
    quote_micros = Column(BigInteger)
    seconds = Column(Integer, nullable=False)
    tokens = Column(Integer, nullable=False)
    measured_tokens = Column(BigInteger)
    elapsed = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)
    closed_at = Column(String)


class CostRecord(Base):
    __tablename__ = "opc_cost_records"
    __table_args__ = (
        UniqueConstraint("call_id", "source", "reference", name="uq_opc_charge_origin"),
        UniqueConstraint("call_id", "source", "currency", "sequence", name="uq_opc_charge_sequence"),
        UniqueConstraint("call_id", "source", "reverses", name="uq_opc_charge_reversal"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    call_id = Column(String, ForeignKey("opc_cost_calls.id"), nullable=False, index=True)
    source = Column(String, nullable=False)
    reference = Column(String, nullable=False)
    sequence = Column(Integer, nullable=False)
    kind = Column(String, nullable=False)
    micros = Column(BigInteger)
    currency = Column(String, nullable=False)
    reverses = Column(String)
    final = Column(Boolean, nullable=False)
    actor_id = Column(String, ForeignKey("users.id"), nullable=False)
    created_at = Column(String, nullable=False)


class Rework(Base):
    __tablename__ = "opc_reworks"
    __table_args__ = (
        UniqueConstraint("goal_id", "trigger_key", name="uq_opc_rework_trigger"),
        UniqueConstraint("auto_slot", name="uq_opc_quality_round"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    grant_id = Column(String, ForeignKey("opc_grants.id"))
    trigger_key = Column(String, nullable=False)
    auto_slot = Column(String)
    mode = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    snapshot = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class Control(Base):
    __tablename__ = "opc_controls"
    __table_args__ = (
        UniqueConstraint("goal_id", "version", name="uq_opc_control_version"),
        UniqueConstraint("waiting_key", name="uq_opc_control_wait"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    task_id = Column(String, ForeignKey("tasks.id"), nullable=False)
    plan_id = Column(String, ForeignKey("opc_plans.id"), nullable=False)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False)
    execution_id = Column(String, ForeignKey("opc_step_leases.id"))
    waiting_key = Column(String)
    action = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    state = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    checks = Column(JSON, nullable=False)
    proof = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)
    applied_at = Column(String)
    stopped_at = Column(String)


class Gate(Base):
    __tablename__ = "opc_space_limits"
    __table_args__ = (
        UniqueConstraint("space_id", "version", name="uq_opc_space_limit_version"),
    )
    id = Column(String, primary_key=True)
    space_id = Column(String, ForeignKey("opc_spaces.id"), nullable=False, index=True)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False)
    version = Column(Integer, nullable=False)
    dispatch_paused = Column(Boolean, nullable=False)
    adjustments_paused = Column(Boolean, nullable=False)
    channel = Column(String, nullable=False)
    fingerprint = Column(String, nullable=False)
    impact = Column(JSON, nullable=False)
    created_at = Column(String, nullable=False)


class Replay(Base):
    __tablename__ = "opc_replay_counts"
    __table_args__ = (
        UniqueConstraint("goal_id", "operation", name="uq_opc_replay_operation"),
    )
    id = Column(String, primary_key=True)
    goal_id = Column(String, ForeignKey("opc_goals.id"), nullable=False, index=True)
    operation = Column(String, nullable=False)
    count = Column(Integer, nullable=False)
    created_at = Column(String, nullable=False)
    last_at = Column(String, nullable=False)
