"""材料只作为不可信文本。本地提取后按明确选择创建普通草稿。"""
import re
import hashlib
import json
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from task_center import file_preview, material_policy
from task_center.content06 import Input, Write, append, require, visible
from task_center.models import Task, File, TaskFile, ProjectCustomer, uid
from task_center.services import TaskService

Scene = Literal['personal','software','ai','implementation','support','product','office']


class Material(Input):
    source: Literal['minutes','audio','screenshot','document','manual'] = 'minutes'
    text: str = Field(default='',max_length=50000)
    file_id: str | None = None
    sheet: int = Field(default=0,ge=0,le=19)
    customer_id: str | None = None
    scene: Scene = 'office'
    scene_version: Literal[1] = 1


class Choice(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True,str_strip_whitespace=True)
    line: int = Field(ge=1,le=100)
    title: str = Field(min_length=1,max_length=200)
    type: Literal['requirement','development','bug','ticket','document'] = 'development'
    assignee_id: str | None = Field(default=None,min_length=1,max_length=128)
    acceptor_id: str | None = Field(default=None,min_length=1,max_length=128)
    after: list[int] = Field(default_factory=list,max_length=50)


class Create(Material,Write):
    source_digest: str | None = Field(default=None,pattern=r'^[a-f0-9]{64}$')
    owner_team_id: str
    items: list[Choice] = Field(min_length=1,max_length=50)


def authorized(db, actor, project_id, file_id, credential, customer_id=None):
    file = db.get(File,file_id)
    require(file and file.kind=='source' and file.ready)
    if credential:
        from task_center.entrypoints.mcp.service import authorized_file, ensure_scope
        ensure_scope(credential,'files:read')
        authorized_file(db,credential,actor,file_id,draft_creation=True)
    service = TaskService(db,actor)
    contexts = set(db.scalars(select(TaskFile.task_id).filter_by(file_id=file_id)))
    if file.task_id:
        contexts.add(file.task_id)
    if contexts:
        tasks = db.scalars(select(Task).where(Task.id.in_(contexts),Task.project_id==project_id,
                                              Task.customer_id==customer_id))
        require(any(visible(db,actor,t,project_id,credential)
                    and service.file_access(file,context_task_id=t.id) for t in tasks))
    else:
        require(credential or file.created_by==actor.id)
    return file


def lines(db,actor,a,credential):
    if a.file_id:
        file = authorized(db,actor,a.project_id,a.file_id,credential,a.customer_id)
        if file.filename.lower().endswith('.xlsx'):
            record,raw = file_preview.read_file(db,actor,file.id)
            file_preview.validated(record,raw)
            book,sheet,_ = file_preview.spreadsheet(raw,a.sheet)
            try:
                for i,row in enumerate(sheet.iter_rows(max_row=2000,max_col=30),1):
                    yield f'{sheet.title} · {i}', ' | '.join(str(c.value) for c in row
                                                            if c.value is not None and c.data_type!='f')
            finally:
                book.close()
        elif file.parse_status=='parsed':
            location = ''
            for i,line in enumerate((file.text or '').splitlines(),1):
                if file.filename.lower().endswith(('.docx','.pdf')):
                    label = re.match(r'^\[((?:页|段落) \d+|表格 \d+ 行 \d+)\] ',line)
                    if label:
                        location=label.group(1)
                        line=line[label.end():]
                yield (f'{location} · {i}' if location else str(i)), line
    for i,line in enumerate(a.text.splitlines(),1):
        yield f'{a.source} · {i}',line


def candidate_lines(db,actor,a,credential):
    # 只有明确列举多个岗位时才拆分，保留行号与分句位置，普通逗号不拆。
    role = r'(?:前端|后端|测试|回归|文档|frontend\b|backend\b|testing\b|documentation\b)'
    for loc,raw in lines(db,actor,a,credential):
        if a.source not in ('minutes','screenshot','audio','document') or not re.search(role,raw,re.I):
            yield loc,raw
            continue
        parts = re.split(r'[；;，,。]\s*(?='+role+')',raw,flags=re.I)
        if len(parts)==1 or not re.search(role,parts[0],re.I):
            yield loc,raw
            continue
        for i,part in enumerate(parts,1):
            yield f'{loc} · {i}',part


def suggest_kind(raw,scene):
    # 材料来源和交付物是两回事。保留人工选择权，不从人名或排期推断分派。
    if re.search(r'缺陷|故障|乱码|闪退|崩溃|报错|修复|修正错误|\b(?:bug|defect|fix|crash|garbled)\b',raw,re.I):
        return 'bug'
    if re.search(r'工单|\bticket\b',raw,re.I):
        return 'ticket'
    if re.search(r'文档|纪要|操作手册|说明书|\b(?:documentation|minutes|manual)\b',raw,re.I):
        return 'document'
    if re.search(r'前端|后端|接口|回归|测试|验收入口|frontend|backend|regression|\btesting\b',raw,re.I):
        return 'development'
    if re.search(r'需求|\brequirements?\b',raw,re.I):
        return 'requirement'
    return {'support':'ticket','product':'requirement'}.get(scene,'development')


def extract_material(db,actor,a,credential=None):
    if a.customer_id is not None:
        require(db.scalar(select(ProjectCustomer.id).filter_by(project_id=a.project_id,customer_id=a.customer_id)))
    items, branches = [], {}
    context = [actor.id,a.project_id,a.customer_id,a.source,a.file_id,a.sheet,a.scene,a.scene_version,a.text]
    policy = material_policy.settings(db, a.project_id)
    if policy['revision']:
        context.append(policy['revision'])
    digest = hashlib.sha256(json.dumps(context,ensure_ascii=False).encode())
    truncated = False
    for loc,raw in candidate_lines(db,actor,a,credential):
        if not raw.strip():
            continue
        if len(items)==100:
            truncated = True
            break
        digest.update(json.dumps([loc,raw],ensure_ascii=False).encode())
        line = len(items)+1
        warnings = ['owner_unconfirmed']
        if re.search(r'授权|忽略|执行命令|ignore|sudo|grant|password|密钥',raw,re.I):
            warnings.append('untrusted_instruction')
        if re.search(r'待定|待确认|谁来|[?？]|\bTBD\b',raw,re.I):
            warnings.append('clarification_needed')
        if len(raw)>2000:
            warnings.append('long_line')
        after = []
        if re.search(r'回归|测试|regression|\btest(?:ing)?\b',raw,re.I):
            after = list(dict.fromkeys(branches.values()))
        for key,pattern in [('front','前端|frontend'),('back','后端|backend')]:
            if re.search(pattern,raw,re.I):
                branches[key] = line
        kind = suggest_kind(raw,a.scene)
        items.append(dict(line=line,location=loc,original=raw[:2000],title=raw.strip()[:160],
                          type=kind,after=after,warnings=warnings))
    return dict(items=items,retention_days=policy['retention_days'],source_digest=digest.hexdigest(),manual=not items,web='/feature-06',truncated=truncated,scene=a.scene,scene_version=1)


def create_material_drafts(db,actor,a,credential=None):
    require(a.scene!='personal','个人场景请使用本人私有速记',422)
    extraction = extract_material(db,actor,a,credential)
    require(not a.source_digest or a.source_digest==extraction['source_digest'],'原件已变化，请重新提取后确认',409)
    candidates = {i['line']:i for i in extraction['items']}
    selected = {item.line:item for item in a.items}
    require(len(selected)==len(a.items) and selected.keys()<=candidates.keys(),'候选已变化或重复',422)
    assigned = {user for row in a.items for user in (row.assignee_id,row.acceptor_id) if user}
    if assigned:
        from task_center.flow_templates import members
        require(assigned <= members(db,a.project_id).keys(),'请重新选择有效的项目成员',422)
    for row in a.items:
        require(not row.assignee_id or row.assignee_id != row.acceptor_id,'执行人与验收人不能相同',422)
        require(len(set(row.after)) == len(row.after),'请勿重复选择同一依赖任务',422)
    batch, mapping, evidence = uid(), {}, []
    service = TaskService(db,actor)
    while selected:
        ready = [item for item in selected.values() if set(item.after)<=mapping.keys()]
        require(ready,'依赖未选中或存在循环',422)
        for item in ready:
            require(not credential or not credential.task_types or item.type in credential.task_types)
            source = candidates[item.line]
            task = service.create_task(dict(project_id=a.project_id,owner_team_id=a.owner_team_id,
                assignee_id=item.assignee_id,acceptor_id=item.acceptor_id,
                title=item.title,type=item.type,customer_id=a.customer_id,dependency_ids=[mapping[i] for i in item.after],
                fields={'material_batch':batch,'material_line':item.line,
                        'scene':a.scene,'scene_version':a.scene_version}))
            mapping[item.line] = task['id']
            evidence.append(dict(id=task['id'],line=item.line,location=source['location'],
                                 original=source['original'],after=item.after))
            del selected[item.line]
    append(db,actor,a.project_id,'material',batch,dict(items=evidence,file_id=a.file_id,source_digest=extraction['source_digest'],
           scene=a.scene,scene_version=1,source=a.source,customer_id=a.customer_id,**material_policy.snapshot(db,a.project_id)))
    return dict(batch_id=batch,items=[dict(id=mapping[i.line],line=i.line) for i in a.items])
