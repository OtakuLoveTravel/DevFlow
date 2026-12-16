"""流程定义和无副作用预演。运行、领取和验收始终由任务服务及 05 控制。"""
from typing import Literal, Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator
from task_center.task_types import TASK_TYPES
from sqlalchemy import select
from task_center.content06 import Input, Write, Revision, append, latest, heads, manager, require
from task_center.services import TaskService, recycled
from task_center.models import ProjectMember, User, Task, TaskCollaborator, Project, uid

Text = Annotated[str, Field(min_length=1,max_length=200)]


class Condition(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    field: Literal['type','priority','status']
    value: Text

    @model_validator(mode='after')
    def known_value(self):
        allowed = {'type':TASK_TYPES,'priority':{'urgent','high','normal','low'},
                   'status':{'draft','todo','in_progress','paused','pending_review','accepted','cancelled'}}
        if self.value not in allowed[self.field]:
            raise ValueError('请使用已定义的业务字段值')
        return self


class Node(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, str_strip_whitespace=True)
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,48}$')
    title: Text
    role: Text
    display_name: str = Field(default="", max_length=48)
    mode: Literal['human','ai','hybrid'] = 'human'
    owner_id: str = Field(default='',max_length=128)
    queue: str = Field(default='',max_length=200)
    fallback_id: str = Field(default='',max_length=128)
    skills: list[Text] = Field(default_factory=list,max_length=20)
    inputs: str = Field(default='',max_length=500)
    output: Text
    workspace: str = Field(default='',pattern=r'^[a-zA-Z0-9_-]{0,64}$')
    after: list[Text] = Field(default_factory=list,max_length=50)
    join: Literal['all','any'] = 'all'
    unselected: Literal['manual'] | None = None
    condition: Condition | None = None
    review: bool = False
    timeout_minutes: int = Field(default=120,ge=1,le=43200)
    concurrency: int = Field(default=1,ge=1,le=32)
    on_failure: Literal['manual','retry','return'] = 'manual'
    retry_limit: int = Field(default=0,ge=0,le=5)


class SaveFlow(Write):
    name: Text
    previous: str | None = None
    nodes: list[Node] = Field(min_length=1,max_length=50)
    enabled: bool = True


class Preview(Input):
    template_version: Text
    task_id: Text


def graph(nodes):
    require(any(not n['review'] for n in nodes),'至少需要一个执行步骤',422)
    pending = {n['id']:set(n['after']) for n in nodes}
    require(len(pending)==len(nodes), '步骤编号重复', 422)
    outgoing = {key:[] for key in pending}
    for n in nodes:
        key = n['id']
        require(len(pending[key])==len(n['after']) and pending[key] <= pending.keys(), '前置步骤无效', 422)
        require(n['join']=='all' or (len(pending[key])>1 and n['unselected']=='manual'), '任一汇合须指定未选分支转人工', 422)
        for src in pending[key]:
            outgoing[src].append(key)
    sinks = [n for n in nodes if not outgoing[n['id']]]
    require(len(sinks)==1 and sinks[0]['review'] and sinks[0]['mode']=='human', '须汇合到唯一人工验收出口',422)
    stages, ancestors = [], {}
    while pending:
        stage = [key for key,deps in pending.items() if deps <= ancestors.keys()]
        require(stage, '步骤存在循环', 422)
        stages.append(stage)
        for key in stage:
            deps = pending.pop(key)
            ancestors[key] = deps.union(*(ancestors[d] for d in deps))
    return stages, outgoing, ancestors


def members(db, project_id):
    return {u.id:u for u in db.scalars(select(User).join(ProjectMember,ProjectMember.user_id==User.id)
            .where(ProjectMember.project_id==project_id,User.role!='viewer',User.active.is_(True)))}


def save_flow(db,actor,a):
    require(manager(db,actor,a.project_id))
    body = a.model_dump(include={'name','enabled','nodes'})
    graph(body['nodes'])
    previous = db.get(Revision,a.previous) if a.previous else None
    if a.previous:
        require(previous and previous.project_id==a.project_id and previous.kind=='flow')
    return append(db,actor,a.project_id,'flow',previous.stream if previous else uid(),body,a.previous)


def list_flows(db,actor,a):
    return {'items':[dict(id=r.id,version=r.version,**r.body) for r in heads(db,a.project_id,'flow')]}


def discover(db,actor,a,credential=None):
    return {'items':[dict(template_version=r.id,version=r.version,name=r.body['name'])
                     for r in heads(db,a.project_id,'flow') if r.body['enabled']]}


class Simulate(Input):
    task_id: Text
    nodes: list[Node] = Field(min_length=1,max_length=50)


def simulate(db,actor,a):
    require(manager(db,actor,a.project_id))
    return evaluate(db,actor,a.project_id,a.task_id,[n.model_dump() for n in a.nodes],None,False)


def preview_flow(db, actor, template_version, project_id, task_id):
    row = db.get(Revision,template_version)
    require(row and row.project_id==project_id and row.kind=='flow')
    inactive = not row.body['enabled'] or latest(db,project_id,'flow',row.stream).id!=row.id
    return evaluate(db,actor,project_id,task_id,[dict(n) for n in row.body['nodes']],row.id,inactive)


def select_branches(task, nodes, stages, outgoing):
    """条件确定时裁剪尚未创建的分支，不自动取消实例或绕过必需输入。"""
    by_id = {n['id']:n for n in nodes}
    omitted = set()
    for stage in stages:
        for key in stage:
            node = by_id[key]
            cond = node['condition']
            value = getattr(task,cond['field']) if cond else None
            if (value and value!=cond['value']) or (node['after'] and omitted.issuperset(node['after'])):
                if node['review']:
                    return nodes,[]
                omitted.add(key)
    if not omitted:
        return nodes,[]
    selected, skipped = [], []
    for n in nodes:
        if n['id'] in omitted:
            skipped.append(dict(id=n['id'],title=n['title'],condition=n['condition']))
            continue
        # 不遗留悬空的上游工作，全部汇合的必需材料不能因条件变化消失。
        if outgoing[n['id']] and omitted.issuperset(outgoing[n['id']]):
            return nodes,[]
        if omitted.intersection(n['after']):
            if n['join']!='any':
                return nodes,[]
            deps = [d for d in n['after'] if d not in omitted]
            n = dict(n,after=deps)
            if len(deps)==1:
                n.update(join='all',unselected=None)
        selected.append(n)
    return selected,skipped


def evaluate(db,actor,project_id,task_id,nodes,version,inactive):
    task = db.get(Task,task_id)
    service = TaskService(db,actor,member_operations=bool(actor.agent_id))
    require(task and task.project_id==project_id and not recycled(task) and service.can_access(task))
    stages, outgoing, ancestors = graph(nodes)
    nodes, skipped = select_branches(task,nodes,stages,outgoing)
    if skipped:
        stages, outgoing, ancestors = graph(nodes)
    people = members(db,project_id)
    gaps, candidates = [], {}
    if inactive:
        gaps.append('inactive_version')
    if db.get(Project,project_id).status!='active' or task.status not in ('todo','in_progress') or task.blocked_reason:
        gaps.append('inactive_task')
    if not service.manages(task):
        gaps.append('permission')
    workers = {n['owner_id'] or n['fallback_id'] for n in nodes if not n['review']}
    workers.add(task.assignee_id)
    workers.update(db.scalars(select(TaskCollaborator.user_id).filter_by(task_id=task.id)))
    for i,n in enumerate(nodes):
        key = n['id']
        owner = n['owner_id'] or (n['fallback_id'] if n['queue'] else '')
        candidates[key] = [u.id for u in people.values() if u.available and not u.must_change_password and set(n['skills']) <= set(u.skills or [])]
        if n['review']:
            candidates[key] = [uid for uid in candidates[key] if uid not in workers and
                               (outgoing[key] or uid==task.acceptor_id)]
        if not owner or owner not in candidates[key]:
            gaps.append(key+':owner')
        if n['review']:
            if owner in workers or (outgoing[key] and owner==task.acceptor_id==actor.id):
                gaps.append(key+':self_review')
            if n['mode']!='human' or (not outgoing[key] and owner!=task.acceptor_id):
                gaps.append(key+':reviewer')
        if n['condition'] and getattr(task,n['condition']['field'])!=n['condition']['value']:
            gaps.append(key+':manual_condition')
        if n['mode']!='human' and not n['workspace']:
            gaps.append(key+':workspace')
        for other in nodes[:i]:
            if other['id'] in ancestors[key] or key in ancestors[other['id']]:
                continue
            if n['workspace'] and n['workspace'].casefold()==other['workspace'].casefold():
                gaps.append(key+':workspace_conflict')
        if n['on_failure']=='retry' and not n['retry_limit']:
            gaps.append(key+':retry_limit')
    return dict(template_version=version,project_id=project_id,task_id=task_id,task_version=task.version,
                skipped=skipped,nodes=nodes,stages=stages,next=outgoing,candidates=candidates,gaps=gaps,ready=not gaps,
                impact=[dict(step=n['id'],output=n['output'],to=outgoing[n['id']]) for n in nodes])
