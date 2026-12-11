"""保守补齐用户明确的草稿日期与人员指令；绝不分析附件或模型输出。"""
from datetime import date,datetime,timedelta,timezone
import re
from zoneinfo import ZoneInfo
from sqlalchemy import select
from task_center.models import User,ProjectMember
from task_center.integrations.records import Message

SHANGHAI=ZoneInfo('Asia/Shanghai')
_WEEKDAYS={'一':0,'二':1,'三':2,'四':3,'五':4,'六':5,'日':6,'天':6,**{str(i):i-1 for i in range(1,8)}}
_DATE=re.compile(r'\d{4}-\d{2}-\d{2}|(?:本|这|下)(?:个)?(?:周|星期|礼拜)(?:周|星期)?[一二三四五六日天1-7]')
_DEADLINE=re.compile(r'截止|最迟|最晚|到期|期限|完成|交付|结束|交稿')
_STRONG_DEADLINE=re.compile(r'截止|最迟|最晚|到期|期限|交付|交稿')
_ASSIGN=re.compile(r'(?:^|[。！？!?；;\n])\s*(?:由|安排|让|交给|指派给|指定)?(?P<names>[^。！？!?；;\n]{1,60}?)(?:负责|完成|执行|处理|来做|接手)')
_ROLE_ASSIGN=re.compile(r'(?:负责人|执行人)(?:统一)?(?:设置为|调整为|改成|改为|设为|是|为|[:：])\s*(?P<names>[^。！？!?；;\n]+)')


def business_moment(value):
    try:
        stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(SHANGHAI)
    except (ValueError,TypeError,OverflowError):return None


def project_roster(db,project_id):
    if not project_id:return []
    users=db.scalars(select(User).join(ProjectMember,ProjectMember.user_id==User.id).where(ProjectMember.project_id==project_id,User.active==True).order_by(User.name,User.id))
    return [{'id':user.id,'name':user.name} for user in users if isinstance(user.name,str) and user.name.strip()]


def anchored_conversation_messages(db,conversation,run):
    """真实时间顺序截至本轮user输入；保留同一时刻的原读取顺序。"""
    ident=getattr(run,'message_id',None)
    anchor=db.get(Message,ident) if ident else None
    if not anchor or anchor.conversation_id!=conversation.id or anchor.role!='user' or business_moment(anchor.created_at) is None:return []
    messages=list(db.scalars(select(Message).where(Message.conversation_id==conversation.id).order_by(Message.created_at)))
    messages=sorted(enumerate(messages),key=lambda pair:(business_moment(pair[1].created_at) or datetime.min.replace(tzinfo=timezone.utc),pair[0]))
    result=[]
    for _,message in messages:
        if business_moment(message.created_at) is not None:result.append(message)
        if message.id==anchor.id:return result
    return []


def anchored_user_messages(db,conversation,run):
    return [message for message in anchored_conversation_messages(db,conversation,run) if message.role=='user']


def _instruction_text(text):
    value=re.sub(r'```[\s\S]*?```','',str(text or ''))
    value=re.sub(r'^\s*>.*$','',value,flags=re.M)
    value=re.sub(r'`[^`]*`|《[^》]*》|「[^」]*」|“[^”]*”','',value)
    value=re.sub(r'[\w\u4e00-\u9fff./\\-]+\.(?:docx?|xlsx?|pptx?|pdf|png|jpe?g|txt|csv)\b','',value,flags=re.I)
    return value


def _deadline_events(text,anchor):
    events=[]
    for found in _DATE.finditer(text):
        token=found.group(0)
        left=max(text.rfind(mark,0,found.start()) for mark in ('。','！','？',';','；','\n'))+1
        right=min([i for mark in ('。','！','？',';','；','\n') if (i:=text.find(mark,found.end()))>=0] or [len(text)])
        clause=text[left:right]
        if not _DEADLINE.search(clause) and text.strip()!=token:continue
        if re.search(r'(?:不要|无需|不用|别)(?:再)?(?:设置|修改|更改|调整|变更).*(?:截止|期限|完成日期)',clause):continue
        if re.search(r'历史|实际完成|已经|来源|附件|文档|举例|例如',clause) and not _STRONG_DEADLINE.search(clause):continue
        try:
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}',token):value=date.fromisoformat(token)
            elif anchor:
                weekday=_WEEKDAYS[token[-1]]
                monday=anchor.date()-timedelta(days=anchor.weekday())
                value=monday+timedelta(days=weekday+(7 if token.startswith('下') else 0))
            else:continue
        except (ValueError,KeyError):continue
        events.append((found.start(),value.isoformat()))
    for found in re.finditer(r'(?:清空|取消|不设(?:置)?|留空)(?:任务)?(?:截止时间|截止日期|截止日|期限)|(?:截止时间|截止日期|截止日|期限)(?:清空|取消|不设(?:置)?|留空)',text):events.append((found.start(),None))
    return events


def _candidate(value):
    value=re.split(r'[,，](?=\s*(?:截止|最迟|最晚|到期|期限|验收))',value,maxsplit=1)[0].strip()
    value=re.sub(r'^(?:请)?(?:把)?(?:(?:这些|所有|全部|上述|本次)(?:草稿|任务))?(?:都|统一)?(?:交给|由|安排|让|指定)?','',value).strip()
    return value.strip(' ：:，,')


def _resolve_names(value,roster):
    """全名精确且唯一，整组都可解析才应用；不把近音字或部分姓名映射到人。"""
    by_name={}
    for row in roster:by_name.setdefault(row['name'],[]).append(row['id'])
    value=_candidate(value)
    if not value:return None,False
    names=sorted(by_name,key=len,reverse=True);ids=[];cursor=0
    while cursor<len(value):
        separator=re.match(r'[\s、，,/]+|以及|和|与|及',value[cursor:])
        if separator:cursor+=separator.end();continue
        name=next((name for name in names if value.startswith(name,cursor)),None)
        if not name:
            # 有明确人名位置但无法唯一匹配时，不让模型猜字或沿用更早的人选。
            pieces=re.split(r'[\s、，,/]+|以及|和|与|及',value)
            looks=all(re.fullmatch(r'[\u4e00-\u9fff·]{2,5}|[A-Za-z][A-Za-z0-9_.-]{1,30}',part) for part in pieces if part)
            temporal=bool(re.search(r'周|星期|礼拜|明天|今天|后天|月底|最迟|最晚|截止|任务|项目|需求|测试|全部|已经|之前|不要|无需',value))
            return None,bool(looks and not temporal)
        if len(by_name[name])!=1:return None,True
        ids.append(by_name[name][0]);cursor+=len(name)
    return list(dict.fromkeys(ids)),bool(ids)


def explicit_draft_intent(db,conversation,run):
    roster=project_roster(db,conversation.project_id);messages=anchored_user_messages(db,conversation,run)
    result={'fields':{},'people_explicit':False,'people_ambiguous':False}
    for message in messages:
        text=_instruction_text(message.content);anchor=business_moment(message.created_at)
        dates=_deadline_events(text,anchor)
        if dates:result['fields']['due_date']=max(dates,key=lambda pair:pair[0])[1]
        groups=sorted([*_ASSIGN.finditer(text),*_ROLE_ASSIGN.finditer(text)],key=lambda match:match.start())
        for group in groups:
            ids,explicit=_resolve_names(group.group('names'),roster)
            if not explicit:continue
            result['people_explicit']=True;result['people_ambiguous']=not bool(ids)
            for key in ('owner_ids','assignee_id','collaborator_ids'):result['fields'].pop(key,None)
            if ids:result['fields'].update(owner_ids=ids,assignee_id=ids[0],collaborator_ids=ids[1:])
    return result


def apply_draft_intent(data,intent):
    result=dict(data)
    if intent.get('people_ambiguous'):
        for key in ('owner_ids','assignee_id','collaborator_ids'):result.pop(key,None)
    result.update(intent.get('fields',{}))
    return result
