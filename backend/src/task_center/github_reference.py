"""Read-only, unauthenticated previews of public GitHub references."""
import json
import re
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.core.security import get_principal

router = APIRouter(prefix='/api/v1/github-references',tags=['GitHub public references'])
GITHUB_ISSUE_FIELD = 'github_issue_url'
_PATH = re.compile(r'/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})/(issues|pull)/([1-9][0-9]{0,9})/?')
_TITLE = re.compile(r'^(?:#{1,6}\s+)?(?:acceptance\s+criteria|definition\s+of\s+done|验收标准|验收要求|完成条件)\s*[:：]?\s*#*\s*$', re.I)
_MAX_JSON = 512_000


def parse_github_reference(value):
    if not isinstance(value,str) or len(value)>1000 or re.search(r'[\x00-\x20\\]',value.strip()):
        raise AppError('INVALID_GITHUB_REFERENCE','只支持 github.com 的 HTTPS Issue 或 PR 链接',422)
    try:
        url=urlsplit(value.strip())
        match=_PATH.fullmatch(url.path)
        if url.scheme!='https' or url.netloc.lower()!='github.com' or not match:
            raise ValueError()
        owner,repo,kind,number=match.groups()
        if repo in ('.','..') or repo.endswith('.'):
            raise ValueError()
    except ValueError:
        raise AppError('INVALID_GITHUB_REFERENCE','只支持 github.com 的 HTTPS Issue 或 PR 链接',422) from None
    return dict(kind='issue' if kind=='issues' else 'pull',owner=owner,repo=repo,number=int(number),
                url=f'https://github.com/{owner}/{repo}/{kind}/{number}')


def normalize_github_issue_fields(data):
    # Ordinary TaskService validation also protects storage/API callers that skip the UI.
    fields=data.get('fields',{})
    if GITHUB_ISSUE_FIELD not in fields:
        return
    value=fields[GITHUB_ISSUE_FIELD]
    if value=='' or value is None:
        data['fields']={k:v for k,v in fields.items() if k!=GITHUB_ISSUE_FIELD}
        return
    item=parse_github_reference(value)
    if item['kind']!='issue':
        raise AppError('INVALID_GITHUB_REFERENCE','任务来源请使用 Issue 链接；PR 请附在交付证据中',422)
    data['fields']={**fields,GITHUB_ISSUE_FIELD:item['url']}


def _clean(value,limit):
    if not isinstance(value,str):
        return ''
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]','',value).strip()[:limit]


def acceptance_criteria(body):
    selected=[]
    started=False
    in_fence=False
    for line in body.splitlines():
        if re.match(r'^\s{0,3}(?:```|~~~)',line):
            if started:
                break
            in_fence=not in_fence
            continue
        if in_fence:
            continue
        if not started:
            started=bool(_TITLE.fullmatch(line.strip()))
            continue
        if re.match(r'^\s{0,3}#{1,6}\s+',line):
            break
        if re.match(r'^\s*(?:[-*+]|\d+[.)])\s+',line):
            selected.append(line.strip())
        elif not line.strip() and selected:
            break
        elif line.strip():
            break
        if len(selected)>=30:
            break
    return '\n'.join(selected)[:4000]


def github_reference(item, *, transport=None):
    # Use a fixed host and fixed parameters. Never fetch a URL delivered by the user or by GitHub.
    endpoint='issues' if item['kind']=='issue' else 'pulls'
    source=f"https://api.github.com/repos/{item['owner']}/{item['repo']}/{endpoint}/{item['number']}"
    try:
        with httpx.Client(transport=transport,trust_env=False,follow_redirects=False,
                          timeout=httpx.Timeout(5.0,connect=3.0)) as client:
            with client.stream('GET',source,headers={'Accept':'application/vnd.github+json','User-Agent':'DevFlow-Public-Reference'}) as response:
                if response.status_code==404:
                    raise AppError('GITHUB_NOT_PUBLIC','无法读取该链接。私有仓库可只关联原链接，再手动填写内容。',404)
                if response.status_code in (403,429):
                    raise AppError('GITHUB_RATE_LIMITED','GitHub 暂时限制读取。可以只关联链接。',429)
                if response.status_code!=200:
                    raise AppError('GITHUB_UNAVAILABLE','暂时无法读取 GitHub。可以只关联链接。',502)
                body=bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body)>_MAX_JSON:
                        raise AppError('GITHUB_UNAVAILABLE','GitHub 返回内容过长。可以只关联链接。',502)
        data=json.loads(body)
    except (httpx.HTTPError,ValueError):
        raise AppError('GITHUB_UNAVAILABLE','暂时无法读取 GitHub。可以只关联链接。',502) from None
    if not isinstance(data,dict) or not _clean(data.get('title'),200):
        raise AppError('GITHUB_UNAVAILABLE','GitHub 未返回可用内容。可以只关联链接。',502)
    if item['kind']=='issue' and 'pull_request' in data:
        raise AppError('INVALID_GITHUB_REFERENCE','该编号属于 PR，请在送验时添加。',422)
    text=_clean(data.get('body'),12000)
    result={**item,'title':_clean(data['title'],200),'description':text if item['kind']=='issue' else '',
            'criteria':acceptance_criteria(text) if item['kind']=='issue' else ''}
    head=data.get('head')
    if item['kind']=='pull' and isinstance(head,dict):
        sha=head.get('sha')
        if isinstance(sha,str) and re.fullmatch(r'[0-9a-f]{40}',sha):
            result.update(head_sha=sha,commit_url=f"https://github.com/{item['owner']}/{item['repo']}/commit/{sha}")
    return result


class Preview(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    url:str=Field(min_length=1,max_length=1000)
    project_id:str=Field(min_length=1,max_length=128)
    task_id:str|None=Field(default=None,min_length=1,max_length=128)


@router.post('/preview')
def preview_reference(data:Preview, actor=Depends(get_principal), db=Depends(get_db)):
    from task_center.services import TaskService
    service=TaskService(db,actor)
    if actor.agent_id or not service.project_access(data.project_id):
        raise AppError('FORBIDDEN','无权访问该项目',403)
    item=parse_github_reference(data.url)
    if data.task_id:
        task=service.get_task(data.task_id)
        if task['project_id']!=data.project_id or 'submit' not in task.get('allowed_actions',[]):
            raise AppError('FORBIDDEN','仅当前有送验权限的人员可读取 PR 预览',403)
        if item['kind']!='pull':
            raise AppError('INVALID_GITHUB_REFERENCE','送验预览只读取 GitHub PR 链接',422)
    elif not service.can_create_tasks(data.project_id) or item['kind']!='issue':
        raise AppError('FORBIDDEN','仅有权创建项目任务时可读取 Issue 预览',403)
    return github_reference(item)
