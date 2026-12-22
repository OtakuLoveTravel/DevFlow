"""同团队及同项目共享排期，备注只随有权限的维护记录返回。"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import false, or_, select, true

from task_center.core.errors import AppError
from task_center.core.security import reads_organization
from task_center.models import AuditEvent, Availability, ProjectMember, TeamMember, User
from task_center.organization import begin_write


def _scope(actor, *, manage=False):
    if actor.agent_id or (manage and actor.role == 'viewer'):
        return false()
    if actor.role == 'admin' or (not manage and reads_organization(actor)):
        return true()
    shared = [User.id == actor.id]
    for model, key in ((TeamMember, TeamMember.team_id), (ProjectMember, ProjectMember.project_id)):
        own = select(key).where(model.user_id == actor.id)
        if manage:
            own = own.where(model.role == 'manager')
        shared.append(User.id.in_(select(model.user_id).where(key.in_(own))))
    return or_(*shared)


def members(db, actor):
    rows = select(User.id, User.name).where(_scope(actor, manage=True)).order_by(User.name, User.id)
    return [dict(row) for row in db.execute(rows).mappings()]


def _records(actor, compact=False):
    columns = [Availability.id, Availability.user_id, User.name.label('user_name'),
               Availability.kind, Availability.start_date, Availability.end_date]
    if not compact:
        columns.extend([Availability.version, Availability.reason, _scope(actor, manage=True).label('can_manage')])
    return select(*columns).join(User, User.id == Availability.user_id).where(_scope(actor))


def _visible(row):
    data = dict(row)
    if not data.get('can_manage'):
        data.pop('reason', None)
    return data


def periods(db, actor, *, compact=False):
    query = _records(actor, compact)
    if compact:
        # 保留国际日期变更线两侧的当地今天。历史数据由假期页按需读取。
        earliest = datetime.now(timezone.utc).date() - timedelta(days=1)
        query = query.where(Availability.end_date >= earliest.isoformat())
    return [_visible(row) for row in db.execute(query.order_by(
        Availability.start_date, Availability.end_date, User.name, Availability.id)).mappings()]


def _validate(data):
    if data['kind'] not in ('leave', 'vacation'):
        raise AppError('VALIDATION_ERROR', '请选择请假或休假', 422)
    reason = data['reason']
    if not isinstance(reason, str) or len(reason) > 1000:
        raise AppError('VALIDATION_ERROR', '假期备注最多1000字', 422)
    data['reason'] = reason.strip()
    for key in ('start_date', 'end_date'):
        try:
            value = data[key]
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except (ValueError, TypeError):
            raise AppError('VALIDATION_ERROR', '请填写有效的起止日期', 422)
    if data['end_date'] < data['start_date']:
        raise AppError('VALIDATION_ERROR', '结束日期不能早于开始日期', 422)


def maintain(db, actor, data, ident=None, *, remove=False):
    begin_write(db, actor)
    fields = {'kind', 'start_date', 'end_date', 'reason'}
    if set(data) - fields - ({'expected_version'} if ident else {'user_id'}):
        raise AppError('VALIDATION_ERROR', '假期字段无效', 422)
    if ident:
        old = db.execute(_records(actor).where(Availability.id == ident)).mappings().one_or_none()
        if not old:
            raise AppError('NOT_FOUND', '假期记录不存在或不可见', 404)
        if not old['can_manage']:
            raise AppError('FORBIDDEN', '无权维护该成员请假', 403)
        if type(data.get('expected_version')) is not int or old['version'] != data['expected_version']:
            raise AppError('VERSION_CONFLICT', '假期记录已变更，请刷新后重试', 409)
        record = db.get(Availability, ident)
    else:
        user_id = data.get('user_id', actor.id)
        if not isinstance(user_id, str) or not db.scalar(select(User.id).where(
                User.id == user_id, _scope(actor, manage=True))):
            raise AppError('FORBIDDEN', '无权维护该成员请假', 403)
        record = Availability(user_id=user_id, kind='leave', reason='', version=1)

    if remove:
        db.delete(record)
    else:
        values = {key: data.get(key, getattr(record, key)) for key in fields}
        _validate(values)
        duplicate = select(Availability.id).where(
            Availability.user_id == record.user_id, Availability.id != ident,
            Availability.start_date == values['start_date'], Availability.end_date == values['end_date'])
        if db.scalar(duplicate):
            raise AppError('CONFLICT', '该成员已有相同日期的假期记录', 409)
        for key, value in values.items():
            setattr(record, key, value)
        if ident:
            record.version += 1
        db.add(record)
    db.flush()
    operation = 'delete' if remove else 'update' if ident else 'create'
    db.add(AuditEvent(actor_id=actor.id, action='leave.' + operation,
                      details=dict(id=record.id, user_id=record.user_id, version=record.version)))
    result = {'id': ident, 'deleted': True} if remove else _visible(db.execute(
        _records(actor).where(Availability.id == record.id)).mappings().one())
    db.commit()
    return result
