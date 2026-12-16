"""Deterministic draft suggestions. No model calls and no task writes."""
from datetime import date, timedelta
import re

from task_center.services import TaskService
from task_center.today_plan import today


def _matches(pattern, text):
    bounded = '|'.join(r'(?<![a-z])' + term + r'(?![a-z])' if term.isascii() else term
                       for term in pattern.split('|'))
    return re.search(bounded, text, re.I)


def parse(text, members, base):
    title = text.strip().partition('\n')[0][:300]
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
    for key,pattern in [('assignee_id','执行人|负责人|指派给|assignee|由'),('acceptor_id','验收人|reviewer|acceptor')]:
        match = re.search('(?:'+pattern+r')\s*[:：]?\s*@?([^，,。;；\n]+)',text,re.I)
        if match:
            matches = [m['id'] for m in members if match[1].startswith(m['name'])]
            if len(matches)==1:
                result[key] = matches[0]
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
    task = parse(text,opts['members'],today())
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
    duplicates = {r['id']:dict(id=r['id'],number=r['number']) for r in rows if r['title']==task['title']}
    return dict(task=task,duplicates=list(duplicates.values()),missing=[k for k in required if not task.get(k)])
