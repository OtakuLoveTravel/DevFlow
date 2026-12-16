"""活动与个人报告的持久化边界。"""
from sqlalchemy import Boolean, Column, Integer, JSON, String, UniqueConstraint

from task_center.models import Base, fk, now, pk


class Source(Base):
    __tablename__ = 'activity_sources'
    __table_args__ = (UniqueConstraint('project_id', 'name'),)
    id = pk()
    project_id = fk('projects')
    name = Column(String, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    token_hash = Column(String, nullable=False)
    owner = fk('users')


class Activity(Base):
    __tablename__ = 'development_activities'
    __table_args__ = (UniqueConstraint('project_id', 'source', 'event_id'),)
    id = pk()
    project_id = fk('projects')
    source = Column(String, nullable=False)
    event_id = Column(String, nullable=False)
    task_id = fk('tasks', True)
    actor_id = fk('users')
    occurred_at = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    outcome = Column(String, nullable=True)
    automated = Column(Boolean, nullable=False, default=False)
    evidence_ref = Column(String, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    history = Column(JSON, nullable=False, default=list)


class Brief(Base):
    __tablename__ = 'evidence_briefs'
    id = pk()
    project_id = fk('projects')
    actor_id = fk('users')
    created_at = Column(String, nullable=False, default=now)
    content = Column(JSON, nullable=False)


class RiskSetting(Base):
    __tablename__ = 'project_risk_settings'
    __table_args__ = (UniqueConstraint('project_id', 'key'),)
    id = pk()
    project_id = fk('projects')
    actor_id = fk('users')
    key = Column(String, nullable=False)
    disabled = Column(Boolean, nullable=False)
    updated_at = Column(String, nullable=False, default=now)
