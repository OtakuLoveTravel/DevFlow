"""知识只引用当前可见、同客户、同版本的已验收任务；无全局结果缓存。"""
from datetime import datetime, timezone, timedelta
from typing import Literal, Annotated
from pydantic import Field
from sqlalchemy import select
from task_center.content06 import Input, Write, Revision, append, heads, latest, require, visible, manager
from task_center.models import Task, ProjectCustomer, Delivery, TaskReview, ARCHIVED_DELIVERY

Content = Annotated[str, Field(min_length=1,max_length=2000)]


class Search(Input):
    query: str = Field(default='',max_length=200)
    customer_id: str | None = None
    applies: str = Field(default='',max_length=200)


class Prepare(Input):
    source_id: str
    source_version: int


class Draft(Write):
    source_id: str
    source_version: int
    previous: str | None = None
    symptom: Content
    cause: Content
    solution: Content
    verification: Content
    caution: Content
    applies: Content


class Review(Write):
    entry_id: str
    decision: Literal['publish','reject','retire']
    days: int = Field(default=90,ge=1,le=365)
    note: str = Field(default='',max_length=1000)


class Feedback(Write):
    entry_id: str
    action: Literal['cite','helpful','outdated']
    note: str = Field(default='',max_length=500)


def linked(db, project_id, customer_id):
    return customer_id is None or bool(db.scalar(select(ProjectCustomer.id).filter_by(
        project_id=project_id,customer_id=customer_id)))


def search_similar_tasks(db,actor,a,credential=None):
    if not linked(db,a.project_id,a.customer_id):
        return {'items':[]}
    rows = select(Task).filter_by(project_id=a.project_id,customer_id=a.customer_id).where(
        Task.title.contains(a.query,autoescape=True)).order_by(Task.updated_at.desc())
    items = []
    for t in db.scalars(rows):
        if a.applies and a.applies.strip().casefold()!=str((t.fields or {}).get('applies') or '').strip().casefold():
            continue
        if visible(db,actor,t,a.project_id,credential):
            items.append(dict(id=t.id,title=t.title,number=t.number,status=t.status,version=t.version))
            if len(items)==50:
                break
    return {'items':items}


def accepted_delivery(db, task_id):
    return db.scalar(select(Delivery).join(TaskReview,TaskReview.delivery_id==Delivery.id).where(
        Delivery.task_id==task_id, TaskReview.task_id==task_id, TaskReview.result=='accept',
        Delivery.summary!=ARCHIVED_DELIVERY).order_by(Delivery.version.desc()).limit(1))


def prepare_knowledge(db,actor,a):
    task = db.get(Task,a.source_id)
    require(visible(db,actor,task,a.project_id))
    require(task.status=='accepted' and task.version==a.source_version,'来源已变化，请重新检索',409)
    require(linked(db,a.project_id,task.customer_id))
    delivery = accepted_delivery(db,task.id)
    fields = task.fields or {}
    def field(key):
        value = fields.get(key)
        return value[:2000] if isinstance(value,str) else ''
    return dict(symptom=field('symptom') or task.title[:2000],cause=field('cause'),
                solution=(delivery.summary or '')[:2000] if delivery else field('solution'),
                verification=(delivery.test_evidence or '')[:2000] if delivery else field('verification'),
                applies=field('applies'),caution=field('caution'))


def source(db,actor,pid,body,credential=None):
    t = db.get(Task,body['source_id'])
    if (visible(db,actor,t,pid,credential) and t.status=='accepted' and t.version==body['source_version']
            and t.customer_id==body['customer_id'] and linked(db,pid,t.customer_id)):
        if body.get('delivery_id'):
            delivery = accepted_delivery(db,t.id)
            if not delivery or delivery.id!=body['delivery_id'] or delivery.version!=body['delivery_version']:
                return None
        return t


def save_knowledge_draft(db,actor,a,credential=None):
    task = db.get(Task,a.source_id)
    require(visible(db,actor,task,a.project_id,credential))
    require(task.status=='accepted' and task.version==a.source_version,'仅支持最新已验收来源',409)
    require(linked(db,a.project_id,task.customer_id))
    stream = 'knowledge:'+task.id
    body = a.model_dump(exclude={'request_id','project_id','previous'})
    current = latest(db,a.project_id,'knowledge',stream)
    if current:
        require(current.body['author']==actor.id or manager(db,actor,a.project_id))
    delivery = accepted_delivery(db,task.id)
    if delivery:
        body.update(delivery_id=delivery.id,delivery_version=delivery.version)
    body.update(customer_id=task.customer_id,author=actor.id,state='draft',
                method='plugin' if credential else 'manual')
    return append(db,actor,a.project_id,'knowledge',stream,body,a.previous)


def current_entry(db,actor,a):
    r = db.get(Revision,a.entry_id)
    require(r and r.kind=='knowledge' and r.project_id==a.project_id and source(db,actor,a.project_id,r.body))
    require(latest(db,a.project_id,'knowledge',r.stream).id==r.id,'知识版本已变化',409)
    return r


def review_knowledge(db,actor,a):
    require(manager(db,actor,a.project_id))
    r = current_entry(db,actor,a)
    require(r.body['author']!=actor.id,'不可自审')
    require(r.body['state'] in ('draft','published') and
            (a.decision!='reject' or r.body['state']=='draft'),'当前状态不可审核',409)
    state = {'publish':'published','reject':'rejected','retire':'retired'}[a.decision]
    body = dict(r.body,state=state,reviewer=actor.id,note=a.note,
                expires_at=(datetime.now(timezone.utc)+timedelta(days=a.days)).isoformat())
    return append(db,actor,a.project_id,'knowledge',r.stream,body,r.id)


def valid(body):
    return body['state']=='published' and body['expires_at']>datetime.now(timezone.utc).isoformat()


def search_knowledge(db,actor,a,credential=None,*,inbox=False):
    items = []
    for r in heads(db,a.project_id,'knowledge'):
        b = r.body
        if b['customer_id']!=a.customer_id:
            continue
        if inbox:
            if b['author']!=actor.id and not manager(db,actor,a.project_id):
                continue
        elif not valid(b):
            continue
        t = source(db,actor,a.project_id,b,credential)
        if not t or (a.applies and a.applies.casefold() != b['applies'].strip().casefold()):
            continue
        if not any(a.query.casefold() in text.casefold() for text in
                   (t.title,b['symptom'],b['cause'],b['solution'],b['applies'])):
            continue
        item = dict(b,id=r.id,version=r.version,updated_at=r.created_at,title=t.title,number=t.number)
        if inbox:
            item['feedback'] = [f.body for f in db.scalars(select(Revision).filter_by(
                project_id=a.project_id,kind='feedback',stream='feedback:'+r.id))]
            if b['state']=='published' and not valid(b):
                item['state']='expired'
        else:
            item.pop('note',None)
        items.append(item)
    return {'items':items}


def feedback(db,actor,a):
    r = current_entry(db,actor,a)
    require(valid(r.body),'该版本已过期或停用',409)
    stream = 'feedback:'+r.id
    previous = latest(db,a.project_id,'feedback',stream)
    return append(db,actor,a.project_id,'feedback',stream,dict(action=a.action,note=a.note),
                  previous.id if previous else None)
