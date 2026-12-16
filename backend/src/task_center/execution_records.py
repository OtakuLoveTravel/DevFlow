"""执行证据与流程快照，任务状态及写租约仍由原服务持有。"""
from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from task_center.core.database import Base
from task_center.entrypoints.mcp.models import new_id, now


class StepEvent(Base):
    __tablename__ = 'execution_step_events'
    __table_args__ = (UniqueConstraint('credential_id', 'request_id'),)
    cursor: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'), index=True)
    user_id: Mapped[str]
    credential_id: Mapped[str]
    request_id: Mapped[str]
    attempt_id: Mapped[str]
    step_id: Mapped[str]
    session_alias: Mapped[str]
    kind: Mapped[str]
    summary: Mapped[str]
    occurred_at: Mapped[str]
    received_at: Mapped[str] = mapped_column(default=now)


class Handoff(Base):
    __tablename__ = 'execution_handoffs'
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'), index=True)
    user_id: Mapped[str]
    lease_id: Mapped[str] = mapped_column(unique=True)
    version: Mapped[int]
    evidence: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)


class FlowRun(Base):
    __tablename__ = 'execution_flows'
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'), primary_key=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    children: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)


class Operation(Base):
    __tablename__ = 'execution_operations'
    __table_args__ = (UniqueConstraint('user_id', 'request_id'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'), index=True)
    user_id: Mapped[str]
    request_id: Mapped[str]
    action: Mapped[str]
    digest: Mapped[str]
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(default=now)


class FlowNode(Base):
    __tablename__ = 'execution_nodes'
    task_id: Mapped[str] = mapped_column(ForeignKey('tasks.id'), primary_key=True)
    root_id: Mapped[str] = mapped_column(ForeignKey('execution_flows.task_id'), index=True)
    node_id: Mapped[str]
    workspace: Mapped[str] = mapped_column(index=True)
