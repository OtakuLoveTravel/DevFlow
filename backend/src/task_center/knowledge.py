"""知识只引用当前可见、同客户、同版本的已验收任务；无全局结果缓存。"""
import re
from datetime import datetime, timezone, timedelta
from typing import Literal, Annotated
from pydantic import Field
from sqlalchemy import inspect, select, or_
from sqlalchemy.orm import aliased
from task_center.integrations.task_history import stamp
from task_center.content06 import Input, Write, Revision, append, heads, latest, require, visible, manager
from task_center.delivery_origin import archived_sql
from task_center.models import Task, ProjectCustomer, Delivery, TaskReview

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
    # 未选任务时沿用旧回执的请求摘要，不从用户意见里推断任务。
    task_id: str | None = Field(default=None,min_length=1,max_length=128,exclude_if=lambda value:value is None)


def linked(db, project_id, customer_id):
    return customer_id is None or bool(db.scalar(select(ProjectCustomer.id).filter_by(
        project_id=project_id,customer_id=customer_id)))


def search_similar_tasks(db,actor,a,credential=None):
    if not linked(db,a.project_id,a.customer_id):
        return {'items':[]}
    # 先按项目和客户限定，文字匹配不使用外部索引。字面命中优先，
    # 其次按中文连续词组及英文单词覆盖率排列，仅对授权结果排名。
    parts=re.findall(r'(?=([一-鿿]{2}))|([a-z0-9]{2,})',a.query.casefold())
    terms=list(dict.fromkeys(pair or word for pair,word in parts))[:12]
    clauses = [Task.title.contains(a.query,autoescape=True), Task.number.contains(a.query,autoescape=True)]
    if len(terms)>=2:
        clauses += [Task.title.contains(term,autoescape=True) for term in terms]
    rows = select(Task).filter_by(project_id=a.project_id,customer_id=a.customer_id).where(
        or_(*clauses)).order_by(Task.updated_at.desc(),Task.id)
    exact, similar = [], []
    for t in db.scalars(rows):
        if a.applies and a.applies.casefold()!=str((t.fields or {}).get('applies') or '').strip().casefold():
            continue
        if not visible(db,actor,t,a.project_id,credential):
            continue
        item=dict(id=t.id,title=t.title,number=t.number,status=t.status,version=t.version)
        text=t.title.casefold()
        if a.query.casefold() in text or a.query.casefold() in t.number.casefold():
            exact.append(item)
            if len(exact)==50:
                break
        else:
            score=sum(term in text for term in terms)
            if score>=2 and score*2>=len(terms):
                similar.append((score,item))
    similar.sort(key=lambda pair:-pair[0])
    return {'items':(exact+[item for _,item in similar])[:50]}


def accepted_delivery(db, task_id):
    return db.scalar(select(Delivery).join(TaskReview,TaskReview.delivery_id==Delivery.id).where(
        Delivery.task_id==task_id, TaskReview.task_id==task_id, TaskReview.result=='accept',
        Delivery.summary.is_not(None), ~archived_sql()).order_by(Delivery.version.desc()).limit(1))


def prepare_knowledge(db,actor,a,credential=None):
    task = db.get(Task,a.source_id)
    require(visible(db,actor,task,a.project_id,credential))
    require(task.status=='accepted' and task.version==a.source_version,'来源已变化，请重新检索',409)
    require(linked(db,a.project_id,task.customer_id))
    delivery = accepted_delivery(db,task.id)
    fields = task.fields or {}
    def field(key):
        value = fields.get(key)
        return value[:2000] if isinstance(value,str) else ''
    # 仅从当前可见来源预填，不复制已失效案例或其他客户的旧内容。
    result = dict(symptom=field('symptom') or field('actual') or field('problem') or task.title[:2000],
                  cause=field('cause') or field('root_cause'),
                  solution=((delivery.summary if delivery else None) or field('solution'))[:2000],
                  verification=((delivery.test_evidence if delivery else None) or field('verification'))[:2000],
                  applies=field('applies') or field('version'),caution=field('caution') or field('risks'))
    current = latest(db,a.project_id,'knowledge','knowledge:'+task.id)
    if current and (current.body['author']==actor.id or manager(db,actor,a.project_id)):
        result['previous']=current.id
    return result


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
                   (t.title,t.number,b['symptom'],b['cause'],b['solution'],b['applies'],b['verification'],b['caution'])):
            continue
        item = dict(b,id=r.id,version=r.version,updated_at=r.created_at,title=t.title,number=t.number)
        if inbox:
            item['feedback'] = []
            for f in db.scalars(select(Revision).filter_by(project_id=a.project_id,kind='feedback',stream='feedback:'+r.id)):
                feedback = dict(f.body)
                if feedback.get('task_id'):
                    task = citation_target(db,actor,r,feedback['task_id'],credential)
                    if not task:
                        continue
                    feedback.update(task_number=task.number,task_title=task.title)
                item['feedback'].append(feedback)
            if b['state']=='published' and not valid(b):
                item['state']='expired'
        else:
            item.pop('note',None)
        items.append(item)
    return {'items':items}


def check_feedback(db,actor,a):
    r = current_entry(db,actor,a)
    require(valid(r.body),'该版本已过期或停用',409)
    if a.task_id:
        require(a.action=='cite','仅登记引用时可关联任务',422)
        require(citation_target(db,actor,r,a.task_id))
    return r


def feedback(db,actor,a):
    r = check_feedback(db,actor,a)
    stream = 'feedback:'+r.id
    previous = latest(db,a.project_id,'feedback',stream)
    body = dict(action=a.action,note=a.note)
    if a.task_id:
        body['task_id'] = a.task_id
    return append(db,actor,a.project_id,'feedback',stream,body,previous.id if previous else None)


def citation_target(db,actor,entry,task_id,credential=None):
    task = db.get(Task,task_id)
    if (visible(db,actor,task,entry.project_id,credential) and task.id!=entry.body['source_id']
            and task.status not in ('draft','cancelled') and task.customer_id==entry.body['customer_id']):
        return task


def cited_task_ids(db,actor,project_id,task_ids,start,end,credential=None):
    """只统计明确关联且双方仍可见的历史引用，按目标任务去重。"""
    if not task_ids or not inspect(db.connection()).has_table(Revision.__tablename__):
        return set()
    entry = aliased(Revision)
    rows = select(Revision,entry).join(entry,Revision.stream=='feedback:'+entry.id).where(
        Revision.project_id==project_id, Revision.kind=='feedback', entry.project_id==project_id,
        entry.kind=='knowledge',Revision.body['action'].as_string()=='cite',
        Revision.body['task_id'].as_string().in_(task_ids))
    result = set()
    for feedback,case in db.execute(rows):
        task_id = feedback.body['task_id']
        at = stamp(feedback.created_at)
        if task_id in result or at>=end or (start is not None and at<start):
            continue
        # 已到期的案例仍可作为当时的引用事实，不能用于新的引用。
        if (case.body.get('state')=='published' and stamp(case.created_at)<=at<stamp(case.body['expires_at'])
                and source(db,actor,project_id,case.body,credential)
                and citation_target(db,actor,case,task_id,credential)):
            result.add(task_id)
    return result
