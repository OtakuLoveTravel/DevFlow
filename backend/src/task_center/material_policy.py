"""项目的摘录保留期限、作者逐批同意与当前可见范围。原始附件始终沿用文件权限。"""
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pydantic import Field
from sqlalchemy import func, or_, select

from task_center.content06 import Input, Write, Revision, append, latest, manager, require, visible
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import AuditEvent, ProjectMember, Task, User
from task_center.knowledge import linked


class Batch(Input):
    batch_id: str = Field(min_length=1, max_length=128)


class Policy(Write):
    expected_revision: str | None
    allow_sharing: bool
    retention_days: int | None = Field(ge=1, le=36500)


class Consent(Batch, Write):
    expected_revision: str | None
    policy_revision: str
    shared: bool


def clock():
    return datetime.now(UTC)


def _key(project):
    return 'mp:' + sha256(project.encode()).hexdigest()


def settings(db, project):
    row = latest(db, project, 'material_policy', _key(project))
    return dict(revision=row.id, **row.body) if row else dict(
        revision=None, retention_days=None, allow_sharing=False)


def save_policy(db, actor, a):
    require(manager(db, actor, a.project_id))
    body = dict(allow_sharing=a.allow_sharing, retention_days=a.retention_days)
    result = append(db, actor, a.project_id, 'material_policy', _key(a.project_id), body, a.expected_revision)
    return dict(revision=result['id'], **body)


def snapshot(db, project):
    rules = settings(db, project)
    days = rules['retention_days']
    return dict(policy_revision=rules['revision'],
                expires_at=(clock() + timedelta(days=days)).isoformat() if days else None)


def _member(db, user_id, project):
    return bool(db.scalar(select(ProjectMember.id).where(
        ProjectMember.project_id == project, ProjectMember.user_id == user_id)))


def _shared(row, grant, rules):
    return bool(grant and rules['allow_sharing'] and grant.actor_id == row.actor_id
                and grant.body.get('shared') and grant.body.get('policy_revision') == rules['revision'])


def _read(db, actor, row, rules, grant):
    from task_center.material_drafts import authorized

    require(row and not row.body.get('expired'))
    body, project = row.body, row.project_id
    expires = body.get('expires_at')
    require(not expires or expires > clock().isoformat())
    require(linked(db, project, body.get('customer_id')))
    own = actor.id == row.actor_id
    shared = _shared(row, grant, rules)
    # Only selected excerpts of pasted text can be shared. A file always needs its own access checks.
    if body.get('file_id'):
        require(own)
        authorized(db, actor, project, body['file_id'], None, body.get('customer_id'))
    readers = [actor]
    if not own:
        require(shared and not actor.agent_id and actor.role != 'viewer' and _member(db, actor.id, project))
        author = db.get(User, row.actor_id)
        require(author and author.active and author.role != 'viewer' and _member(db, author.id, project))
        readers.append(principal_for_user(author))
    items = []
    for item in body['items']:
        task = db.get(Task, item['id'])
        require(all(visible(db, person, task, project) for person in readers)
                and task.customer_id == body.get('customer_id'))
        items.append(dict(item, number=task.number, title=task.title))
    require(items)
    details = dict(items=items, expires_at=expires, shared=shared, own=own,
                   can_share=bool(own and not actor.agent_id and actor.role != 'viewer'
                                  and not body.get('file_id') and rules['allow_sharing']
                                  and _member(db, actor.id, project)))
    if own:
        return {**body, **details, 'share_revision':grant.id if grant else None,
                'policy_revision':rules['revision']}
    return details


def _batch(db, project, ident):
    return db.scalar(select(Revision).filter_by(kind='material', project_id=project, stream=ident))


def batch_details(db, actor, a):
    row = _batch(db, a.project_id, a.batch_id)
    grant = latest(db, a.project_id, 'material_sharing', 'share:' + a.batch_id)
    return _read(db, actor, row, settings(db, a.project_id), grant)


def set_sharing(db, actor, a):
    rules = settings(db, a.project_id)
    require(rules['revision'] == a.policy_revision, '版本已变化，请刷新', 409)
    row = _batch(db, a.project_id, a.batch_id)
    require(row and actor.id == row.actor_id and not actor.agent_id)
    stream = 'share:' + a.batch_id
    grant = latest(db, a.project_id, 'material_sharing', stream)
    current = _read(db, actor, row, rules, grant)
    require(current['can_share'] and current['shared'] != a.shared)
    result = append(db, actor, a.project_id, 'material_sharing', stream,
                    dict(shared=a.shared, policy_revision=rules['revision']), a.expected_revision)
    return dict(revision=result['id'], shared=a.shared)


def batches(db, actor, project, rules):
    # Do not enumerate other people's private material or expose counts for inaccessible sources.
    eligible = Revision.actor_id == actor.id
    if rules['allow_sharing'] and actor.role != 'viewer' and _member(db, actor.id, project):
        shares = select(func.substr(Revision.stream, 7)).filter_by(project_id=project, kind='material_sharing').where(
            Revision.body['shared'].as_boolean().is_(True),
            Revision.body['policy_revision'].as_string() == rules['revision'])
        eligible = or_(eligible, Revision.stream.in_(shares))
    rows = select(Revision).filter_by(project_id=project, kind='material').where(
        eligible, Revision.body['expired'].as_boolean().is_not(True)
    ).order_by(Revision.created_at.desc(), Revision.id.desc()).execution_options(yield_per=30)
    result = []
    for row in db.scalars(rows):
        grant = latest(db, project, 'material_sharing', 'share:' + row.stream) if rules['allow_sharing'] else None
        try:
            entry = _read(db, actor, row, rules, grant)
        except AppError as exc:
            if exc.status in (403, 404):
                continue
            raise
        result.append(dict(id=row.stream, at=row.created_at, shared=entry['shared'], own=entry['own']))
        if len(result) == 30:
            break
    return result


def expire_due(db, at=None):
    """Remove expired excerpts and source links, retaining only a dated tombstone. Never edit tasks or files."""
    cutoff = (at or clock()).isoformat()
    query = select(Revision).filter_by(kind='material').where(
        Revision.body['expires_at'].as_string() <= cutoff).limit(200)
    rows = list(db.scalars(query))
    if not rows:
        return 0
    for row in rows:
        row.body = dict(expired=True, expired_at=cutoff)
    db.add(AuditEvent(actor_id='system', action='content.expire_material', details={'count':len(rows)}))
    db.commit()
    return len(rows)
