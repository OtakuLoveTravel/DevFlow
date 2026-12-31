"""Persistent records owned by assistant, delivery notifications and reporting."""
from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import (
    Boolean, Column, DDL, select, ForeignKey, Index, Integer, JSON, String, Table, Text, UniqueConstraint, event, text,
)
from sqlalchemy.orm import Mapped, mapped_column
from task_center.core.database import Base
from task_center.integrations import report_index_v1, report_index_v2


def uid():
    return uuid4().hex


def now():
    return datetime.now(timezone.utc).isoformat()


class Setting(Base):
    __tablename__ = 'settings'
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class MailAccount(Base):
    __tablename__ = 'mail_accounts'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String, index=True)
    email: Mapped[str] = mapped_column(String)
    name: Mapped[str] = mapped_column(String, default='')
    smtp_host: Mapped[str] = mapped_column(String, default='')
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    security: Mapped[str] = mapped_column(String, default='starttls')
    auth_type: Mapped[str] = mapped_column(String, default='password')
    secret_env: Mapped[str] = mapped_column(String, default='')
    secret_file: Mapped[str] = mapped_column(String, default='')
    encrypted_secret: Mapped[str] = mapped_column(Text, default='')
    oauth_token_url: Mapped[str] = mapped_column(String, default='')
    oauth_client_id: Mapped[str] = mapped_column(String, default='')
    oauth_client_secret_env: Mapped[str] = mapped_column(String, default='')
    team_ids: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String, default='unverified')
    verified_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[str] = mapped_column(String, default=now)


class Notification(Base):
    __tablename__ = 'notification_outbox'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    dedupe_key: Mapped[str] = mapped_column(String, unique=True)
    task_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    team_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    account_id: Mapped[str | None] = mapped_column(String, nullable=True)
    subscription_id: Mapped[str | None] = mapped_column(String, nullable=True)
    snapshot_id: Mapped[str | None] = mapped_column(String, nullable=True)
    recipient: Mapped[str] = mapped_column(String)
    recipient_user_id: Mapped[str | None] = mapped_column(String, nullable=True)
    subject: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default='preview', index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[str | None] = mapped_column(String, nullable=True)
    locked_until: Mapped[str | None] = mapped_column(String, nullable=True)
    error: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[str] = mapped_column(String, default=now)
    sent_at: Mapped[str | None] = mapped_column(String, nullable=True)


class NotificationAttempt(Base):
    __tablename__ = 'notification_attempts'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    notification_id: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String)
    detail: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[str] = mapped_column(String, default=now)


class ReportSnapshot(Base):
    __table_args__ = (Index(report_index_v1.INDEX_NAME, *report_index_v1.INDEX_COLUMNS),)
    __tablename__ = 'report_snapshots'
    cadence: Mapped[str] = mapped_column(String, default='weekly', server_default='weekly')
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    subject_user_id: Mapped[str | None] = mapped_column(String, nullable=True)
    snapshot_key: Mapped[str] = mapped_column(String, unique=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[str | None] = mapped_column(String, nullable=True)
    team_id: Mapped[str] = mapped_column(String, index=True)
    week_start: Mapped[str] = mapped_column(String)
    cutoff: Mapped[str] = mapped_column(String)
    data: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, default=now)


snapshot_refs = Table(
    'report_snapshot_refs', Base.metadata,
    Column('snapshot_id', String, ForeignKey('report_snapshots.id', ondelete='CASCADE', onupdate='CASCADE'),
           primary_key=True),
    Column('data', JSON, nullable=False),
)
for sql in report_index_v2.CREATE_SQL:
    event.listen(snapshot_refs, 'after_create', DDL(sql).execute_if(dialect='sqlite'))
for sql in report_index_v1.DROP_SQL:
    event.listen(snapshot_refs, 'before_drop', DDL(sql).execute_if(dialect='sqlite'))


class ReportSubscription(Base):
    __tablename__ = 'report_subscriptions'
    __table_args__ = (
        Index('uq_self_report_subscription', 'owner_id', 'team_id', 'report_type', 'cadence',
              unique=True, sqlite_where=text('self_service = 1')),
    )
    cadence: Mapped[str] = mapped_column(String, default='weekly', server_default='weekly')
    self_service: Mapped[bool] = mapped_column(Boolean, default=False, server_default='0')
    month_day: Mapped[int] = mapped_column(Integer, default=0, server_default='0')
    last_month: Mapped[str | None] = mapped_column(String, nullable=True)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String)
    team_id: Mapped[str] = mapped_column(String, index=True)
    report_type: Mapped[str] = mapped_column(String, default='team')
    subject_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    last_error: Mapped[str] = mapped_column(Text, default='')
    status: Mapped[str] = mapped_column(String, default='active')
    recipients: Mapped[list] = mapped_column(JSON, default=list)
    weekday: Mapped[int] = mapped_column(Integer, default=4)
    time: Mapped[str] = mapped_column(String, default='17:30')
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_day: Mapped[str | None] = mapped_column(String, nullable=True)
    resumed_on: Mapped[str | None] = mapped_column(String, nullable=True)
    last_week: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)


class Conversation(Base):
    __tablename__ = 'conversations'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str] = mapped_column(String, default='新会话')
    project_id: Mapped[str | None] = mapped_column(String, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String, ForeignKey('customers.id'), nullable=True)
    owner_team_id: Mapped[str | None] = mapped_column(String, nullable=True)
    provider: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)
    updated_at: Mapped[str] = mapped_column(String, default=now)


class Message(Base):
    __tablename__ = 'messages'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(String, index=True)
    role: Mapped[str] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text, default='')
    file_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(String, default=now)


class GenerationRun(Base):
    __tablename__ = 'generation_runs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(String, index=True)
    message_id: Mapped[str] = mapped_column(String)
    output_message_id: Mapped[str] = mapped_column(String)
    logical_id: Mapped[str] = mapped_column(String, index=True)
    provider: Mapped[str] = mapped_column(String)
    model: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default='pending')
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str] = mapped_column(Text, default='')
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String, default=now)
    completed_at: Mapped[str | None] = mapped_column(String, nullable=True)


class GenerationEvent(Base):
    __tablename__ = 'generation_events'
    __table_args__ = (UniqueConstraint('run_id', 'sequence'),)
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(String, index=True)
    sequence: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String, default=now)


class DraftMeta(Base):
    __tablename__ = 'drafts'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(String, unique=True)
    conversation_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    source_key: Mapped[str] = mapped_column(String, unique=True)
    locked_fields: Mapped[list] = mapped_column(JSON, default=list)


class DraftRevision(Base):
    __tablename__ = 'draft_revisions'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    task_id: Mapped[str] = mapped_column(String, index=True)
    version: Mapped[int] = mapped_column(Integer)
    source_key: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    source: Mapped[str] = mapped_column(String)
    fields: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String, default=now)


class ExportJob(Base):
    __tablename__ = 'export_jobs'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(String, index=True)
    format: Mapped[str] = mapped_column(String)
    filters: Mapped[dict] = mapped_column(JSON)
    task_ids: Mapped[list] = mapped_column(JSON)
    report_data: Mapped[dict] = mapped_column(JSON, default=dict)
    storage_key: Mapped[str] = mapped_column(String, default='')
    status: Mapped[str] = mapped_column(String, default='pending')
    locked_until: Mapped[str | None] = mapped_column(String, nullable=True)
    error: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[str] = mapped_column(String, default=now)
    completed_at: Mapped[str | None] = mapped_column(String, nullable=True)


class BackupManifest(Base):
    __tablename__ = 'backup_manifests'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    storage_key: Mapped[str] = mapped_column(String)
    manifest: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, default=now)


class AssistantToolOperation(Base):
    __tablename__ = 'assistant_tool_operations'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    source_key: Mapped[str] = mapped_column(String, unique=True)
    actor_id: Mapped[str] = mapped_column(String, index=True)
    tool: Mapped[str] = mapped_column(String)
    args_hash: Mapped[str] = mapped_column(String)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(String, default=now)


class AssistantDraft(Base):
    """模型建议独立暂存；人工确认之前不进入 tasks。"""
    __tablename__ = 'assistant_drafts'
    id: Mapped[str] = mapped_column(String, primary_key=True, default=uid)
    conversation_id: Mapped[str] = mapped_column(String, ForeignKey('conversations.id'), index=True)
    source_key: Mapped[str] = mapped_column(String, unique=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    legacy_archive: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    locked_fields: Mapped[list] = mapped_column(JSON, default=list)
    materialized_task_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=now)
    updated_at: Mapped[str] = mapped_column(String, default=now)


class AssistantDraftOperation(Base):
    __tablename__ = 'assistant_draft_operations'
    source_key: Mapped[str] = mapped_column(String, primary_key=True)
    draft_id: Mapped[str] = mapped_column(String, ForeignKey('assistant_drafts.id'), index=True)
    created_at: Mapped[str] = mapped_column(String, default=now)


def latest_snapshot(db, key):
    """取原始版本和后续修订中版本号最高的快照。"""
    ident = db.scalar(select(ReportSnapshot.id).where(
        (ReportSnapshot.snapshot_key == key) | ReportSnapshot.snapshot_key.startswith(key + ':revision:')
    ).order_by(ReportSnapshot.revision.desc()).limit(1))
    return db.get(ReportSnapshot, ident) if ident else None
