"""材料批次回执和追加式版本记录。历史来源只留引用，读取时重新判权。"""
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, Integer, JSON, String, UniqueConstraint, select
from task_center.models import Base, pk, now, ProjectMember, Task, Project
from task_center.services import TaskService, recycled
from task_center.core.errors import AppError
from task_center.opc.scope import personal_project


class Revision(Base):
    __tablename__ = 'content_revisions'
    __table_args__ = (UniqueConstraint('stream', 'version'),)
    id = pk()
    project_id = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    stream = Column(String, nullable=False)
    version = Column(Integer, nullable=False)
    actor_id = Column(String, nullable=False)
    created_at = Column(String, default=now, nullable=False)
    body = Column(JSON, nullable=False)


class Receipt(Base):
    __tablename__ = 'content_receipts'
    id = Column(String, primary_key=True)
    digest = Column(String, nullable=False)
    result = Column(JSON, nullable=False)


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)
    project_id: str = Field(min_length=1, max_length=128)


class Write(Input):
    request_id: str = Field(min_length=1, max_length=128)


def require(ok, message='记录不存在或无权访问', status=403):
    if not ok:
        code = {403:'FORBIDDEN', 409:'VERSION_CONFLICT', 404:'NOT_FOUND'}.get(status, 'VALIDATION_ERROR')
        raise AppError(code, message, status)


def manager(db, actor, project_id):
    if personal_project(project_id):
        return False
    return not actor.agent_id and (actor.role == 'admin' or (
        actor.role != 'viewer' and bool(db.scalar(select(ProjectMember.id).filter_by(
            project_id=project_id,user_id=actor.id,role='manager')))))


def visible(db, actor, task, project_id, credential=None):
    if not task or task.project_id != project_id or recycled(task):
        return False
    if credential:
        from task_center.entrypoints.mcp.service import scoped_member_task, scoped_task
        check = scoped_member_task if 'tasks:manage' in credential.scopes else scoped_task
        try:
            check(db, credential, actor, task.id)
        except AppError:
            return False
        return True
    return TaskService(db, actor).can_access(task)


def latest(db, project_id, kind, stream):
    return db.scalar(select(Revision).filter_by(project_id=project_id,kind=kind,stream=stream)
                     .order_by(Revision.version.desc()).limit(1))


def heads(db, project_id, kind):
    from sqlalchemy import func
    versions = select(Revision.stream, func.max(Revision.version).label('v')).filter_by(
        project_id=project_id,kind=kind).group_by(Revision.stream).subquery()
    return db.scalars(select(Revision).join(versions, (Revision.stream==versions.c.stream) &
                      (Revision.version==versions.c.v)).order_by(Revision.created_at.desc()))


def append(db, actor, project_id, kind, stream, body, previous=None):
    current = latest(db, project_id, kind, stream)
    require((current.id if current else None) == previous, '版本已变化，请刷新', 409)
    row = Revision(project_id=project_id,kind=kind,stream=stream,version=current.version+1 if current else 1,
                   actor_id=actor.id,body=body)
    db.add(row)
    db.flush()
    return dict(id=row.id,version=row.version)
