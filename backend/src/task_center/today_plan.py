"""Owner-only notes and ordering. Team work is always read through the workbench."""
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from zoneinfo import ZoneInfo

from sqlalchemy import Column, ForeignKey, Integer, JSON, String, Text, select

from task_center.core.database import Base
from task_center.core.errors import AppError
from task_center.models import fk, pk, User
from task_center.core.security import principal_for_user
from task_center.services import TaskService

ZONE = ZoneInfo('Asia/Shanghai')


def today():
    return datetime.now(ZONE).date()


class Note(Base):
    __tablename__ = 'personal_notes'
    id = pk()
    user_id = fk('users')
    text = Column(Text, nullable=False)
    day = Column(String, nullable=False)
    remind_at = Column(String)
    waiting = Column(String, nullable=False, default='')
    completed = Column(String)
    converted = Column(String)
    version = Column(Integer, nullable=False, default=1)


class Preferences(Base):
    __tablename__ = 'personal_plans'
    user_id = Column(String, ForeignKey('users.id'), primary_key=True)
    version = Column(Integer, nullable=False, default=1)
    days = Column(JSON, nullable=False, default=dict)
    overrides = Column(JSON, nullable=False, default=dict)
    purpose = Column(String)


class Receipt(Base):
    __tablename__ = 'personal_requests'
    id = Column(String, primary_key=True)
    digest = Column(String, nullable=False)
    result = Column(JSON, nullable=False)


def once(db, actor, operation, payload, perform):
    service = TaskService(db, actor)
    service.write_lock()
    key = sha256(json.dumps([actor.id,actor.agent_id,operation,payload['request_id']]).encode()).hexdigest()
    digest = sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    previous = db.get(Receipt,key)
    if previous:
        if previous.digest != digest:
            raise AppError('IDEMPOTENCY_KEY_REUSED','请求编号已使用',409)
        for ident in previous.result.get('ids',[]):
            service.get_task(ident)
        return previous.result
    deferred = db.info.get('defer_commit',False)
    db.info['defer_commit'] = True
    try:
        result = perform()
        db.add(Receipt(id=key,digest=digest,result=result))
        db.flush()
    finally:
        db.info['defer_commit'] = deferred
    service.finish()
    return result


def capture_work(db, actor, request_id, text, remind_at=None, day=None):
    payload = dict(request_id=request_id,text=text,remind_at=remind_at,day=day)
    def create():
        note = Note(user_id=actor.id,text=text,day=day or today().isoformat(),remind_at=remind_at)
        db.add(note)
        db.flush()
        return {'note_id':note.id}
    return once(db,actor,'capture',payload,create)


def owned_note(db,actor,ident,version):
    note = db.scalar(select(Note).where(Note.id==ident, Note.user_id==actor.id))
    if not note:
        raise AppError('NOT_FOUND','找不到速记',404)
    if note.version != version:
        raise AppError('VERSION_CONFLICT','速记已更新，请刷新',409)
    return note


def notes(db,actor):
    rows = db.scalars(select(Note).where(Note.user_id==actor.id).order_by(Note.day,Note.id))
    return [dict(id=n.id,text=n.text,day=n.day,waiting=n.waiting,completed=n.completed,
                 converted=bool(n.converted),remind_at=n.remind_at,version=n.version) for n in rows]


def get_today_plan(db,actor,day:date,credential=None):
    from task_center.workbench import workbench
    key = day.isoformat()
    pref = db.get(Preferences,actor.id)
    overrides = pref.overrides if pref else {}
    personal = notes(db,actor)
    pending = [n for n in personal if not n['completed'] and n['day']<=key]
    done = [n for n in personal if n['completed']==key]
    waiting = [n for n in pending if n['waiting']]
    running, review, later = [], [], []
    seen = set()
    # The execution workbench intentionally omits closed work. Include completed
    # assignments even when another member owns and reviews them.
    if not credential or actor.project_ids:
        human = principal_for_user(db.get(User,actor.id)) if credential else actor
        filters = dict(status='accepted',task_scope='related',assignee_id=actor.id)
        if credential:
            filters.update(project_id=actor.project_ids,type=credential.task_types)
        for row in TaskService(db,human).list_tasks(filters):
            completed = row['accepted_at'] or row['completed_at']
            if completed and datetime.fromisoformat(completed).astimezone(ZONE).date()==day:
                item = {k:row[k] for k in ('id','number','title','status','version','due_date')}
                done.append(dict(item,phase='completed',project=row['project_name']))
            seen.add(row['id'])
    for view in ('review','execute'):
        cursor = None
        while True:
            page = workbench(db,actor,dict(view=view,limit=100,cursor=cursor,phase='all'),credential)
            for row in page['items']:
                ident = row['id']
                if ident in seen:
                    continue
                seen.add(ident)
                item = {k:row[k] for k in ('id','number','title','status','phase','version','due_date','project')}
                item.update(overrides.get(ident,{}))
                if item['status']=='accepted':
                    if datetime.fromisoformat(row['updated_at']).astimezone(ZONE).date()==day:
                        done.append(item)
                elif item.get('day','')>key:
                    later.append(item)
                elif item.get('waiting') or row['phase'] in ('blocked','peer') or (view=='execute' and row['status']=='pending_review'):
                    waiting.append(item)
                elif view=='review':
                    review.append(item)
                else:
                    running.append(item)
            cursor = page['next_cursor']
            if not cursor:
                break
    active = {item['id'] for item in [*pending,*waiting,*running,*review]}
    focus = [i for i in (pref.days.get(key,[]) if pref else []) if i in active]
    yesterday = (day - timedelta(days=1)).isoformat() if day > date.min else ''
    previous = pref.days.get(yesterday, []) if pref else []
    carry = [i for i in previous if i in active and i not in focus][:3-len(focus)]
    return dict(day=key,carry_focus=carry,today=today().isoformat(),version=pref.version if pref else 0,focus=focus,
                purpose=pref.purpose if pref else None,notes=[n for n in pending if not n['waiting']],
                waiting=waiting,running=running,review=review,done=done,active_count=len(active),overloaded=len(active)>3,
                later=later+[n for n in personal if not n['completed'] and n['day']>key])
