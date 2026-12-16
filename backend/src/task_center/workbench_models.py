"""Browser-only action intents. The bearer and confirmation link are never stored."""
from sqlalchemy import Column, ForeignKey, Integer, JSON, String, UniqueConstraint
from task_center.core.database import Base


class TaskIntent(Base):
    __tablename__ = 'task_intents'
    __table_args__ = (UniqueConstraint('credential_id', 'request_hash'),)
    digest = Column(String, primary_key=True)
    request_hash = Column(String, nullable=False)
    parameters_hash = Column(String, nullable=False)
    credential_id = Column(String, ForeignKey('agent_credentials.id'), nullable=False)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    task_id = Column(String, ForeignKey('tasks.id'), nullable=False)
    action = Column(String, nullable=False)
    expected_version = Column(Integer, nullable=False)
    delivery_id = Column(String, nullable=True)
    expires_at = Column(String, nullable=False)
    consumed_at = Column(String, nullable=True)


class CodexRelay(Base):
    """只记录会话指纹和服务端状态。授权链接、目录、对话和本机密钥不入库。"""
    __tablename__ = 'codex_relays'
    id = Column(String, primary_key=True)
    intent_digest = Column(String, unique=True, nullable=False)
    task_id = Column(String, ForeignKey('tasks.id'), index=True, nullable=False)
    user_id = Column(String, ForeignKey('users.id'), nullable=False)
    project_id = Column(String, nullable=False)
    credential_id = Column(String, ForeignKey('agent_credentials.id'), nullable=False)
    device_id = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    branch = Column(String, nullable=False)
    revision = Column(String, nullable=False)
    sessions = Column(JSON, nullable=False)
    state = Column(String, nullable=False)
    max_handoffs = Column(Integer, nullable=False, default=0)
    lease_id = Column(String, unique=True)
    handoff_id = Column(String)
    created_at = Column(String, nullable=False)
    expires_at = Column(String, nullable=False)
