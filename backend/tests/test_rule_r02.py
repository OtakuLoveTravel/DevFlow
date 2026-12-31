"""受控替换单项终止前置。含暂停、人员变化与同轮交付的交叉验收。"""
from sqlalchemy import select
from task_center.models import Task, TaskEvent, AuditEvent
from task_center.integrations.records import Notification
from task_center.entrypoints.mcp.models import TaskLease
from test_api import api_ctx
from test_ticket_workflow import TASKS, draft, action
from test_stage_dispatch import finished, transfer, finish_own
from test_rule_r01 import linked, retrieve
from test_rule_r03 import change_project
from test_rule_r04 import downgrade


def new(c, title, **overrides):
    return action(c,draft(c, title=title, **{'acceptor_id':'admin',**overrides}).json(),'publish')


def swap(c, task, old, replacement, **changes):
    body = dict(expected_version=task['version'], old_dependency_id=old['id'],
                new_dependency_id=replacement['id'], replacement_version=replacement['version'],
                reason='脱敏样表保留两种导出的前三列及顺序',request_id='swap-'+task['id'])
    return c.post(f"{TASKS}/{task['id']}/replace-dependency", json={**body,**changes})


def cancel(c, task):
    return action(c,task,'cancel',reason='原材料已撤回')


def test_single_swap_keeps_other_requirements_and_idempotency(api_ctx):
    c, login, factory, _ = api_ctx
    login('admin')
    env, old = new(c,'联调环境'),new(c,'原样表',assignee_id='bob')
    task = new(c,'核对列序',dependency_ids=[old['id'],env['id']],collaborator_ids=['bob'])
    old = cancel(c,old)
    sample = new(c,'替代件',assignee_id='bob')
    assert retrieve(c,task)['can_replace_dependency']
    response = swap(c,task,old,sample)
    assert response.status_code == 200,response.text
    result = response.json()
    assert result['version']==task['version']+1 and result['dependency_blocked']
    assert set(result['dependency_ids'])=={env['id'],sample['id']} and result['collaborator_ids']==['bob']
    assert swap(c,task,old,sample).json()['version']==result['version']
    assert swap(c,task,old,sample,reason='改用其他材料').json()['code']=='IDEMPOTENCY_KEY_REUSED'
    history = retrieve(c,task)['dependency_replacements']
    assert len(history)==1 and history[0]['old_number']==old['number'] and history[0]['new_number']==sample['number']
    with factory() as db:
        assert len(list(db.scalars(select(TaskEvent).filter_by(task_id=task['id'],action='replace_dependency'))))==1
        notes=list(db.scalars(select(Notification).where(Notification.dedupe_key.contains(':replace_dependency:'))))
        assert {n.recipient_user_id for n in notes}=={'alice','bob'} and len(notes)==2
        assert all(sample['number'] not in n.body and '脱敏样表' not in n.body for n in notes)
    login('alice')
    assert 'dependency_replacements' not in retrieve(c,task)
    assert sample['id'] not in c.get(TASKS+'/'+task['id']+'/events').text
    login('admin')
    finish(c,sample)
    assert retrieve(c,task)['dependency_blocked']
    finish(c,env)
    assert action(c,result,'start')['status']=='in_progress'


def finish(c, task):
    return action(c,action(c,action(c,task,'start'),'submit',summary='已核对'),'accept')


def test_invalid_replacements_and_mid_write_rollback(api_ctx,monkeypatch):
    c, login, factory, _ = api_ctx
    login('admin')
    old,other = new(c,'撤销'),new(c,'保留')
    task = new(c,'不应改变',dependency_ids=[old['id'],other['id']])
    cancelled=cancel(c,old)
    alt=new(c,'等效材料')
    cycle=new(c,'间接依赖',dependency_ids=[new(c,'下一级',dependency_ids=[task['id']])['id']])
    with factory() as db:
        for ident, values in [('another',dict(project_id='secret')),('self-note',dict(recorded_by_self=True))]:
            db.add(Task(**{'id':ident,'number':ident,'title':'不可替换','status':'accepted',
                           'project_id':'project','created_by':'admin','owner_team_id':'team',**values}))
        db.commit()
    for invalid in (task,other,cancelled,cycle,draft(c).json(),dict(id='another',version=1),dict(id='self-note',version=1)):
        assert swap(c,task,cancelled,invalid).status_code in (400,403,404,409,422)
    for kwargs in ({'reason':' '},{'replacement_version':99},{'expected_version':99},{'old_dependency_id':other['id']}):
        assert swap(c,task,cancelled,alt,**kwargs).status_code in (400,409,422)
    login('alice')
    assert swap(c,task,cancelled,alt).status_code==403
    login('admin')
    from task_center.services import TaskService
    from task_center.core.errors import AppError
    # 模拟提交时主管对另一项前置的可见性已被收回。
    visible = TaskService.can_access
    with monkeypatch.context() as patch:
        patch.setattr(TaskService,'can_access',lambda svc,row,write=False:
                      row.id!=other['id'] and visible(svc,row,write))
        hidden = swap(c,task,cancelled,alt)
        assert hidden.status_code==403 and other['id'] not in hidden.text and other['number'] not in hidden.text
    def fail(*_args,**_kwargs):
        raise AppError('TEST_FAILURE','模拟通知故障',409)
    with monkeypatch.context() as patch:
        patch.setattr(TaskService,'_notify',fail)
        assert swap(c,task,cancelled,alt).json()['code']=='TEST_FAILURE'
    unchanged=retrieve(c,task)
    assert unchanged['version']==task['version'] and set(unchanged['dependency_ids'])=={old['id'],other['id']}
    with factory() as db:
        assert not db.scalar(select(TaskEvent).filter_by(action='replace_dependency'))
        assert not db.scalar(select(AuditEvent).filter_by(action='task.dependency_replaced'))
        assert not db.scalar(select(Notification).where(Notification.dedupe_key.contains(':replace_dependency:')))
    assert swap(c,task,cancelled,alt).status_code==200


def test_review_must_return_and_reservation_must_stop_before_swap(api_ctx):
    c, login, factory, _ = api_ctx
    old,delivery=finished(c,login,'development')
    alt,_=finished(c,login,'development')
    task=linked(c,old)
    task=action(c,task,'set_ai_execution',ai_execution_confirmed=True,ai_instructions='仅核对旧样表')
    task=action(c,action(c,task,'start'),'submit',summary='旧样表交付')
    old=cancel(c,action(c,old,'return_accepted',delivery_id=delivery['id'],reason='已撤回'))
    assert swap(c,task,old,alt).status_code==409
    task=action(c,task,'reject',reason='请按脱敏样表复核')
    with factory() as db:
        db.add(TaskLease(task_id=task['id'],credential_id='simulated',assignee_id='alice',
                         expires_at='2099-12-31T00:00:00+00:00'))
        db.commit()
    assert swap(c,task,old,alt).status_code==409
    with factory() as db:
        db.scalar(select(TaskLease)).active=False
        db.commit()
    result=swap(c,task,old,alt).json()
    assert result['progress']==task['progress'] and result['status']=='in_progress'
    assert not result['ai_execution_confirmed'] and result['strict_dependency_ids']==[alt['id']]
    assert result['return_reason']=='请按脱敏样表复核'
    updated=action(c,result,'submit',summary='本版两份脱敏样表')
    assert action(c,updated,'accept',round_evidence_confirmed=True)['delivery_count']==2


def test_changed_scope_uses_linked_new_task_and_rechecks_dependencies(api_ctx):
    c, login, factory, _=api_ctx
    login('admin')
    old,env=new(c,'原样表'),new(c,'环境')
    before=new(c,'单次与批量',dependency_ids=[old['id'],env['id']])
    old=cancel(c,old)
    closed=cancel(c,before)
    after=new(c,'客户正式改为仅单次',related_task_id=closed['id'],dependency_ids=[env['id']])
    assert retrieve(c,after)['related_tasks'][0]['id']==closed['id']
    assert after['dependency_blocked'] and not after['source_file_ids']
    assert swap(c,closed,old,after).status_code==409


def test_paused_and_stale_replacement_blocked_then_demo_end_to_end(api_ctx):
    c,login,factory,_=api_ctx
    req,delivery=finished(c,login,'requirement')
    login('alice')
    stale=finish_own(c,transfer(c,req,'development').json()['ticket'])
    login('admin')
    old=new(c,'原样表')
    env=new(c,'环境核验')
    task=new(c,'演示核验',
        dependency_ids=[old['id'],env['id']],strict_dependency_ids=[old['id']])
    old=cancel(c,old)
    action(c,req,'return_accepted',delivery_id=delivery['id'],reason='列序变化')
    alt,_=finished(c,login,'development')
    change_project(c,'paused')
    downgrade(c)
    assert swap(c,task,old,alt).json()['code']=='PROJECT_PAUSED'
    change_project(c,'active')
    assert retrieve(c,task)['assignment_blocked']
    task=action(c,task,'reassign',assignee_id='bob',reason='原同事已转为只读')
    assert swap(c,task,old,stale).json()['code']=='DEPENDENCY_BLOCKED'
    result=swap(c,task,old,alt).json()
    assert result['dependency_blocked']
    env=action(c,env,'reassign',assignee_id='bob',reason='交接')
    finish(c,env)
    login('bob')
    handover=action(c,action(c,result,'start'),'submit',summary='同版单次、批量两份样表及联调记录')
    login('admin')
    done=action(c,handover,'accept',round_evidence_confirmed=True)
    assert done['status']=='accepted' and not done['actual_release_at']
