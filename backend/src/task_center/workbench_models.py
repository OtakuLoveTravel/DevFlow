"""Browser-only action intents. The bearer and confirmation link are never stored."""
from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint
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
