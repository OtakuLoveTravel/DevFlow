from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from task_center.core.database import Base


def new_id():
    return str(uuid.uuid4())


def now():
    return datetime.now(timezone.utc).isoformat()


class AgentCredential(Base):
    __tablename__ = 'agent_credentials'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String, nullable=False)
    user_id: Mapped[str] = mapped_column(String, ForeignKey('users.id'), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    all_projects: Mapped[bool] = mapped_column(Boolean, default=False, server_default='0')
    project_ids: Mapped[list] = mapped_column(JSON, default=list)
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    task_types: Mapped[list] = mapped_column(JSON, default=list)
    source_file_ids: Mapped[list] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_by: Mapped[str] = mapped_column(String, ForeignKey('users.id'), nullable=False)
    created_at: Mapped[str] = mapped_column(String, default=now)


class TaskLease(Base):
    __tablename__ = 'task_leases'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    task_id: Mapped[str] = mapped_column(String, ForeignKey('tasks.id'), unique=True, nullable=False)
    credential_id: Mapped[str] = mapped_column(String, ForeignKey('agent_credentials.id'), nullable=False)
    assignee_id: Mapped[str] = mapped_column(String, ForeignKey('users.id'), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, default=now)


class IdempotencyRecord(Base):
    __tablename__ = 'idempotency_records'
    __table_args__ = (UniqueConstraint('credential_id', 'tool', 'request_id'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    credential_id: Mapped[str] = mapped_column(String, ForeignKey('agent_credentials.id'), nullable=False)
    tool: Mapped[str] = mapped_column(String, nullable=False)
    request_id: Mapped[str] = mapped_column(String, nullable=False)
    parameter_hash: Mapped[str] = mapped_column(String, nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(String, default=now)


class AgentUpload(Base):
    __tablename__ = 'agent_uploads'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=new_id)
    credential_id: Mapped[str] = mapped_column(String, ForeignKey('agent_credentials.id'), nullable=False)
    task_id: Mapped[str] = mapped_column(String, ForeignKey('tasks.id'), nullable=False)
    lease_id: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    content_type: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)
    received: Mapped[bool] = mapped_column(Boolean, default=False)
    file_id: Mapped[str | None] = mapped_column(String, ForeignKey('files.id'), nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)
