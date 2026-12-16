"""Deterministic draft suggestions. No model calls and no task writes."""
from datetime import date, timedelta
import re

from task_center.services import TaskService
from task_center.today_plan import today


def _matches(pattern, text):
    bounded = '|'.join(r'(?<![a-z])' + term + r'(?![a-z])' if term.isascii() else term
                       for term in pattern.split('|'))
    return re.search(bounded, text, re.I)


_ROLES = {
    'assignee_id': (r'执行人|负责人|指派给|assignee|由', r'处理|执行|负责|跟进'),
    'acceptor_id': (r'验收人|reviewer|acceptor', r'验收|复核'),
}


def _assignments(text, members):
    # Match a whole name, never the first person sharing a name or a name prefix.
    by_name = {}
    for member in members:
        name = member['name'].strip().casefold()
        if name:
            by_name.setdefault(name, []).append(member['id'])
    people = {}
    assigned = set()
    for clause in re.split(r'[，,。；;\n]', text):
        clause = clause.strip()
        for field, (prefix, action) in _ROLES.items():
            match = re.fullmatch(rf'(?:请|由)?\s*@?(.{{1,120}}?)\s*(?:来|负责)?(?:{action})', clause)
            ids = by_name.get(match[1].strip().casefold()) if match else None
            if not ids:
                match = re.search(rf'(?:{prefix})\s*[:：]?\s*@?(.{{1,120}})', clause, re.I)
                ids = by_name.get(match[1].strip().casefold()) if match else None
            if ids:
                people.setdefault(field, set()).update(ids)
                if match.start() == 0 and match.end() == len(clause):
                    assigned.add(clause)
                break
    title = text.strip().partition('\n')[0].strip()
    # Only trim confirmed trailing assignments; keep the full text as the description.
    while True:
        match = re.search(r'[，,；;。]([^，,；;。]+)[。]?$', title)
        if not match or match[1].strip() not in assigned or not title[:match.start()].strip():
            break
        title = title[:match.start()].strip()
    return title, {key: sorted(ids) for key, ids in people.items()}


def parse(text, members, base, *, ambiguous=None):
    title, people = _assignments(text, members)
    title = re.sub(r'^(?:明天|今天)(?:下班前|之前|前)?\s*(?=\S)', '', title) or title
    title = title[:300]
    result = dict(title=title,priority='normal',description=text)
    for kind,pattern in [('bug','缺陷|故障|bug'),('ticket','工单|ticket'),('requirement','需求|requirement'),
                         ('document','文档|文件任务|document'),('development','开发|development')]:
        if _matches(pattern, text):
            result['type'] = kind
            break
    for value,pattern in [('urgent','紧急|urgent'),('high','高优先级|优先级高|high'),('low','低优先级|优先级低|low')]:
        if _matches(pattern, text):
            result['priority'] = value
            break
    if 'type' not in result and _matches('修复|fix',text):
        result['type'] = 'bug'
    for key, ids in people.items():
        if len(ids)==1:
            result[key] = ids[0]
        elif ambiguous is not None:
            ambiguous[key] = ids
    criteria = re.search(r'(?:验收标准|验收条件|acceptance criteria)\s*[:：]?\s*([^\n]+)',text,re.I)
    if criteria:
        result['acceptance_criteria'] = criteria[1]
    explicit = re.search(r'\d{4}-\d\d-\d\d',text)
    weekday = re.search(r'(下|本|这)?周([一二三四五六日天])',text)
    if explicit:
        try:
            result['due_date'] = date.fromisoformat(explicit[0]).isoformat()
        except ValueError:
            pass
    elif weekday:
        offset = '一二三四五六日'.index(weekday[2].replace('天','日'))-base.weekday()
        if weekday[1]=='下' or (not weekday[1] and offset<0):
            offset += 7
        result['due_date'] = (base+timedelta(days=offset)).isoformat()
    elif re.search('明天|tomorrow',text,re.I):
        result['due_date'] = (base+timedelta(days=1)).isoformat()
    elif re.search('今天|today',text,re.I):
        result['due_date'] = base.isoformat()
    return result


def suggest(db, actor, opts, text, credential=None):
    project = opts['project_id']
    ambiguous = {}
    task = parse(text,opts['members'],today(),ambiguous=ambiguous)
    task['project_id'] = project
    if task.get('type') not in {t['id'] for t in opts['types']}:
        task.pop('type',None)
    if len(opts['teams'])==1:
        task['owner_team_id'] = opts['teams'][0]['id']
    required = ['owner_team_id','type','assignee_id','acceptor_id','due_date','acceptance_criteria']
    args = dict(project_id=project,q=task['title'][:200])
    if credential:
        from task_center.workbench import workbench
        rows = [row for view in ('created','execute','review') for row in
                workbench(db,actor,dict(**args,view=view,limit=100),credential)['items']]
    else:
        rows = TaskService(db,actor).list_tasks(args)
    duplicates = {r['id']:dict(id=r['id'],number=r['number']) for r in rows if r['title'].strip().casefold()==task['title'].strip().casefold()}
    similar = []
    if not credential or 'tasks:read' in credential.scopes:
        from task_center.knowledge import Search, search_similar_tasks
        # Quick drafts have no customer field. Never search customer-specific cases here.
        search = Search(project_id=project, query=task['title'][:200])
        matches = search_similar_tasks(db, actor, search, credential)['items']
        similar = [dict(id=r['id'],number=r['number'],title=r['title']) for r in matches[:5]]
    return dict(task=task, duplicates=list(duplicates.values()), similar=similar,
                candidates=ambiguous, missing=[k for k in required if not task.get(k)])
