import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Boolean, JSON, ForeignKey, UniqueConstraint, Index, Text
from task_center.core.database import Base

def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def pk(): return Column(String, primary_key=True, default=uid)
def fk(table, nullable=False): return Column(String, ForeignKey(f"{table}.id"), nullable=nullable)

class User(Base):
    __tablename__ = "users"
    id = pk(); email = Column(String, unique=True, nullable=False); name = Column(String, nullable=False)
    password_hash = Column(String, nullable=False); role = Column(String, default="member", nullable=False)
    active = Column(Boolean, default=True); email_verified = Column(Boolean, default=False)
    skills = Column(JSON, default=list); weekly_capacity = Column(Integer, default=2400); available = Column(Boolean, default=True)
    responsibilities = Column(Text, default="")

class WebSession(Base):
    __tablename__ = "web_sessions"
    id = pk(); token_hash = Column(String, unique=True); user_id = fk("users"); csrf = Column(String); expires_at = Column(String)

class EmailVerification(Base):
    __tablename__ = "email_verifications"
    id = pk(); user_id = fk('users'); token_hash = Column(String,unique=True); expires_at = Column(String)

class Team(Base):
    __tablename__ = "teams"
    id = pk(); name = Column(String, nullable=False); manager_id = fk("users"); default_mail_account_id = Column(String, nullable=True)

class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"),)
    id = pk(); team_id = fk("teams"); user_id = fk("users"); role = Column(String, default="member")

class Project(Base):
    __tablename__ = "projects"
    id = pk(); name = Column(String, nullable=False); description = Column(Text, default=""); mail_account_id = Column(String, nullable=True)

class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)
    id = pk(); project_id = fk("projects"); user_id = fk("users"); role = Column(String, default="member")

class ProjectTeam(Base):
    __tablename__ = "project_teams"
    __table_args__ = (UniqueConstraint("project_id", "team_id"),)
    id = pk(); project_id = fk("projects"); team_id = fk("teams")

class Milestone(Base):
    __tablename__ = "milestones"
    id = pk(); project_id = fk("projects"); name = Column(String); due_date = Column(String)

class FieldTemplate(Base):
    __tablename__ = "field_templates"
    id = pk(); name = Column(String); type = Column(String); fields = Column(JSON, default=dict); version = Column(Integer, default=1)

class Availability(Base):
    __tablename__ = "availability_periods"
    id = pk(); user_id = fk("users"); start_date = Column(String); end_date = Column(String); reason = Column(String, default="")

class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_task_project_state", "project_id", "status", "due_date"), Index("ix_task_assignee", "assignee_id", "status"), Index("ix_task_team", "owner_team_id", "status"))
    id = pk(); number = Column(String, unique=True, nullable=False); title = Column(String, nullable=False)
    type = Column(String, default="development"); priority = Column(String, default="normal")
    project_id = fk("projects"); owner_team_id = fk("teams"); assignee_id = fk("users", True); acceptor_id = fk("users", True)
    status = Column(String, default="draft"); version = Column(Integer, default=1)
    description = Column(Text, default=""); acceptance_criteria = Column(Text, default=""); estimated_minutes = Column(Integer, default=0)
    start_date = Column(String, nullable=True); due_date = Column(String, nullable=True)
    test_date = Column(String, nullable=True); review_date = Column(String, nullable=True); release_date = Column(String, nullable=True)
    progress = Column(Integer, default=0); blocked_reason = Column(Text, default=""); blocked_until = Column(String, nullable=True)
    require_file = Column(Boolean, default=False); fields = Column(JSON, default=dict)
    created_by = fk("users"); created_at = Column(String, default=now); updated_at = Column(String, default=now)
    accepted_at = Column(String, nullable=True); actual_release_at = Column(String, nullable=True); milestone_id = fk("milestones", True)

class TaskCollaborator(Base):
    __tablename__ = "task_collaborators"
    __table_args__ = (UniqueConstraint("task_id", "user_id"),)
    id = pk(); task_id = fk("tasks"); user_id = fk("users")

class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_id"),)
    id = pk(); task_id = fk("tasks"); depends_on_id = fk("tasks")

class WorkLog(Base):
    __tablename__ = "work_logs"
    id = pk(); task_id = fk("tasks"); user_id = fk("users"); work_date = Column(String); minutes = Column(Integer)
    note = Column(Text, default=""); created_at = Column(String, default=now)

class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("task_id", "version"),)
    id = pk(); task_id = fk("tasks"); version = Column(Integer); summary = Column(Text)
    file_ids = Column(JSON, default=list); links = Column(JSON, default=list); test_evidence = Column(Text, default="")
    worklog_ids = Column(JSON, default=list); created_by = fk("users"); created_at = Column(String, default=now)

class TaskReview(Base):
    __tablename__ = "task_reviews"
    id = pk(); task_id = fk("tasks"); delivery_id = fk("deliveries"); reviewer_id = fk("users")
    result = Column(String); reason = Column(Text); created_at = Column(String, default=now)

class TaskEvent(Base):
    __tablename__ = "task_events"
    id = pk(); task_id = fk("tasks"); actor_id = fk("users"); action = Column(String)
    details = Column(JSON, default=dict); created_at = Column(String, default=now)

class PlanVersion(Base):
    __tablename__ = "task_plan_versions"
    id = pk(); task_id = fk("tasks"); version = Column(Integer); start_date = Column(String); due_date = Column(String)
    reason = Column(Text); created_at = Column(String, default=now)

class File(Base):
    __tablename__ = "files"
    id = pk(); task_id = fk("tasks", True); kind = Column(String); filename = Column(String); storage_key = Column(String, unique=True)
    sha256 = Column(String); size = Column(Integer); content_type = Column(String); shared = Column(Boolean, default=False)
    sensitive = Column(Boolean, default=False); created_by = fk("users"); created_at = Column(String, default=now)
    text = Column(Text, default=""); parse_status = Column(String, default="pending"); evidence = Column(JSON, default=list); ready = Column(Boolean, default=False)

class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = pk(); actor_id = Column(String); action = Column(String); details = Column(JSON, default=dict); created_at = Column(String, default=now)
