import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, Boolean, JSON, ForeignKey, UniqueConstraint, Index, Text, text
from task_center.core.database import Base
from task_center.opc import models as opc_models  # noqa: F401 — 注册新库及 Alembic 元数据
from task_center.opc import scope as opc_scope  # noqa: F401 — 团队服务、后台任务和 MCP 使用同一默认范围

def uid(): return uuid.uuid4().hex
def now(): return datetime.now(timezone.utc).isoformat()
def pk(): return Column(String, primary_key=True, default=uid)
def fk(table, nullable=False): return Column(String, ForeignKey(f"{table}.id"), nullable=nullable)

class User(Base):
    __tablename__ = "users"
    id = pk(); email = Column(String, unique=True, nullable=True); name = Column(String, nullable=False)
    username=Column(String,unique=True,nullable=True);must_change_password=Column(Boolean,default=False)
    password_hash = Column(String, nullable=False); role = Column(String, default="member", nullable=False)
    active = Column(Boolean, default=True); email_verified = Column(Boolean, default=False)
    skills = Column(JSON, default=list); weekly_capacity = Column(Integer, default=2400); available = Column(Boolean, default=True)
    locale = Column(String(5), nullable=True)
    gender = Column(String(6), nullable=True)
    responsibilities = Column(Text, default="")

class WebSession(Base):
    __tablename__ = "web_sessions"
    id = pk(); token_hash = Column(String, unique=True); user_id = fk("users"); csrf = Column(String); expires_at = Column(String)

class EmailVerification(Base):
    __tablename__ = "email_verifications"
    id = pk(); user_id = fk('users'); token_hash = Column(String,unique=True); expires_at = Column(String)
    target_email=Column(String,nullable=True)

class Team(Base):
    __tablename__ = "teams"
    id = pk(); name = Column(String, nullable=False); manager_id = fk("users"); default_mail_account_id = Column(String, nullable=True)

class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id"),)
    id = pk(); team_id = fk("teams"); user_id = fk("users"); role = Column(String, default="member")

class Project(Base):
    __tablename__ = "projects"
    created_at = Column(String, default=now)
    status = Column(String,nullable=False,default="active")
    id = pk(); name = Column(String, nullable=False); description = Column(Text, default=""); mail_account_id = Column(String, nullable=True)
    git_url=Column(Text,default='')

class Customer(Base):
    __tablename__='customers'
    id=pk();name=Column(String,unique=True,nullable=False);description=Column(Text,default='')

class ProjectCustomer(Base):
    __tablename__='project_customers'
    __table_args__=(UniqueConstraint('project_id','customer_id'),)
    id=pk();project_id=fk('projects');customer_id=fk('customers');git_branch=Column(String,default='')

class UserWorkspace(Base):
    __tablename__='user_workspaces'
    __table_args__=(UniqueConstraint('user_id','project_id','customer_key'),)
    id=pk();user_id=fk('users');project_id=fk('projects');customer_id=fk('customers',True);customer_key=Column(String,nullable=False,default='');local_directory=Column(Text,nullable=False)

class ImportBatch(Base):
    __tablename__='import_batches'
    id=pk();source_name=Column(String,nullable=False);source_sha256=Column(String,unique=True,nullable=False);source_url=Column(Text,default='');source_storage_key=Column(String,nullable=False);status=Column(String,default='preview');summary=Column(JSON,default=dict);created_by=fk('users');created_at=Column(String,default=now)

class ImportRow(Base):
    __tablename__='import_rows'
    __table_args__=(UniqueConstraint('batch_id','sheet_name','row_number'),)
    id=pk();batch_id=fk('import_batches');row_number=Column(Integer,nullable=False);sheet_name=Column(String,nullable=False);raw=Column(JSON,default=dict);task_id=fk('tasks',True);warnings=Column(JSON,default=list)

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

class AssigneeRecommendation(Base):
    __tablename__='assignee_recommendations'
    id=pk();actor_id=fk('users');project_id=fk('projects');inputs=Column(JSON,default=dict);candidates=Column(JSON,default=list);created_at=Column(String,default=now)

class Availability(Base):
    __tablename__ = "availability_periods"
    __table_args__ = (Index("ix_availability_user_dates", "user_id", "end_date", "start_date"),)
    id = pk(); user_id = fk("users"); start_date = Column(String); end_date = Column(String); reason = Column(String, default="")
    kind = Column(String, nullable=False, default="leave", server_default="leave")
    version = Column(Integer, nullable=False, default=1, server_default="1")

class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (Index("ix_task_project_state", "project_id", "status", "due_date"),
                      Index("ix_task_assignee", "assignee_id", "status"),
                      Index("ix_task_team", "owner_team_id", "status"),
                      Index("ix_opc_private_task_ids", "id", sqlite_where=text(opc_scope.PRIVATE_TASK_SQL)))
    id = pk(); number = Column(String, unique=True, nullable=False); title = Column(String, nullable=False)
    type = Column(String, default="development"); priority = Column(String, default="normal")
    project_id = fk("projects"); owner_team_id = fk("teams"); assignee_id = fk("users", True); acceptor_id = fk("users", True)
    execution_mode = Column(String, nullable=False, default="standard")
    ai_confirmations = Column(JSON, nullable=False, default=dict, server_default="{}")
    ai_execution_confirmed = Column(Boolean, nullable=False, default=False, server_default="0")
    ai_instructions = Column(Text, nullable=False, default="", server_default="")
    ai_confirmed_by = Column(String, nullable=True)
    ai_confirmed_at = Column(String, nullable=True)
    status = Column(String, default="draft"); version = Column(Integer, default=1)
    description = Column(Text, default=""); acceptance_criteria = Column(Text, default=""); estimated_minutes = Column(Integer, default=0)
    deliverable=Column(Text,default='');recommendation_id=fk('assignee_recommendations',True)
    start_date = Column(String, nullable=True); due_date = Column(String, nullable=True)
    test_date = Column(String, nullable=True); review_date = Column(String, nullable=True); release_date = Column(String, nullable=True)
    progress = Column(Integer, default=0); blocked_reason = Column(Text, default=""); blocked_until = Column(String, nullable=True)
    require_file = Column(Boolean, default=False); fields = Column(JSON, default=dict)
    created_by = fk("users"); created_at = Column(String, default=now); updated_at = Column(String, default=now)
    completed_at = Column(String, nullable=True)
    recorded_by_self = Column(Boolean, nullable=False, default=False, server_default='0')
    accepted_at = Column(String, nullable=True); actual_release_at = Column(String, nullable=True); milestone_id = fk("milestones", True)
    actual_start_at=Column(String,nullable=True);actual_test_at=Column(String,nullable=True)
    customer_id=fk('customers',True);source_status=Column(Text,default='');source_batch_id=fk('import_batches',True);source_row=Column(Integer,nullable=True)

class TaskOwner(Base):
    __tablename__ = "task_owners"
    __table_args__ = (UniqueConstraint("task_id", "user_id"),)
    id = pk(); task_id = fk("tasks"); user_id = fk("users")

class TaskCollaborator(Base):
    __tablename__ = "task_collaborators"
    __table_args__ = (UniqueConstraint("task_id", "user_id"),)
    id = pk(); task_id = fk("tasks"); user_id = fk("users")

class TaskLink(Base):
    """每张关联草稿只有一个来源，一张来源单可以拆出多张草稿。"""
    __tablename__ = "task_links"
    task_id = Column(String, ForeignKey("tasks.id"), primary_key=True)
    source_task_id = Column(String, ForeignKey("tasks.id"), nullable=False, index=True)
    stage = Column(String, nullable=True)
    source_round = Column(String, nullable=True)


class TaskDependency(Base):
    __tablename__ = "task_dependencies"
    __table_args__ = (UniqueConstraint("task_id", "depends_on_id"),)
    id = pk(); task_id = fk("tasks"); depends_on_id = fk("tasks")
    # NULL 为普通前置，空串等待首次验收，非空为已锁定的来源轮次。
    source_round = Column(String, nullable=True)

class WorkLog(Base):
    __tablename__ = "work_logs"
    id = pk(); task_id = fk("tasks"); user_id = fk("users"); work_date = Column(String); minutes = Column(Integer)
    note = Column(Text, default=""); created_at = Column(String, default=now)
    started_at = Column(String, nullable=True); ended_at = Column(String, nullable=True)

ARCHIVED_DELIVERY = '原台账材料归档（不代表新流程交付或验收）'


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("task_id", "version"),)
    id = pk(); task_id = fk("tasks"); version = Column(Integer); summary = Column(Text)
    file_ids = Column(JSON, default=list); links = Column(JSON, default=list); test_evidence = Column(Text, default="")
    delivery_review = Column(Text)
    attribution = Column(JSON, nullable=True)
    delivery_review_hints = Column(JSON, default=list, nullable=False, server_default='[]')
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
    test_date=Column(String,nullable=True);review_date=Column(String,nullable=True);release_date=Column(String,nullable=True)

class File(Base):
    __tablename__ = "files"
    id = pk(); task_id = fk("tasks", True); kind = Column(String); filename = Column(String); storage_key = Column(String, unique=True)
    sha256 = Column(String); size = Column(Integer); content_type = Column(String); shared = Column(Boolean, default=False)
    sensitive = Column(Boolean, default=False); created_by = fk("users"); created_at = Column(String, default=now)
    text = Column(Text, default=""); parse_status = Column(String, default="pending"); evidence = Column(JSON, default=list); ready = Column(Boolean, default=False)

class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = pk(); actor_id = Column(String); action = Column(String); details = Column(JSON, default=dict); created_at = Column(String, default=now)

class TaskFile(Base):
    __tablename__='task_files'
    __table_args__=(UniqueConstraint('task_id','file_id'), Index('ix_task_files_file_task','file_id','task_id'))
    id=pk();task_id=fk('tasks');file_id=fk('files');shared=Column(Boolean,default=False)

class DateEffort(Base):
    """显式计算的任务日期投入；绝不伪装为手工填报。"""
    __tablename__ = 'date_efforts'
    task_id = Column(String, ForeignKey('tasks.id'), primary_key=True)
    basis = Column(String, nullable=False)
    start_date = Column(String, nullable=True)
    end_date = Column(String, nullable=True)
    daily_minutes = Column(Integer, nullable=False, default=480)
    participants = Column(JSON, nullable=False, default=list)
    total_minutes = Column(Integer, nullable=False, default=0)
    status = Column(String, nullable=False)
    reason = Column(String, nullable=False, default='')
    calculated_at = Column(String, nullable=False, default=now)
