"""本人补录、认领并开始、交付已有任务。只使用隔离测试库。"""
from datetime import timedelta

import pytest
from sqlalchemy import select

from task_center.integrations.reporting import effective_completion_time
from task_center.models import Delivery, Task, TaskEvent, TaskReview, User
from task_center.today_plan import today
from test_api import api_ctx
from test_mcp import mcp_db
from test_ticket_workflow import TASKS, action, draft


def completed(**values):
    return dict(request_id='personal-record-1', project_id='project', title='整理客户验收反馈', **values)


def todo(client, login, **fields):
    login('admin')
    task = action(client, draft(client, **{'assignee_id':None, **fields}).json(), 'publish')
    login('alice')
    return client.get(f"{TASKS}/{task['id']}").json()


def call(client, task, name, **data):
    return client.post(f"{TASKS}/{task['id']}/{name}", json={
        'expected_version': task['version'], 'request_id': 'my-action-' + task['id'], **data})


def test_record_completed_is_one_personal_fact_without_review_or_hours(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    day = (today()-timedelta(days=today().weekday()+1)).isoformat()
    body = completed(completed_on=day, summary='整理 3 项意见发给项目组')
    url = TASKS+'/record-completed'
    response = client.post(url,json=body)
    assert response.status_code == 200, response.text
    row = response.json()
    assert (row['status'],row['progress'],row['recorded_by_self'])==('accepted',100,True)
    assert row['owner_team_id']=='team' and row['assignee_id']==row['created_by']=='alice'
    assert row['description']==body['summary']
    assert effective_completion_time(row)==row['completed_at']==day and row['created_at']>day
    assert not any(row[k] for k in ('accepted_at','actual_start_at','due_date','actual_release_at',
                                    'ai_execution_confirmed','acceptor_id'))
    assert not {'return_accepted','release','dispatch_test','record_test'} & set(row['allowed_actions'])
    assert client.post(url,json=body).json()['id']==row['id']
    assert client.post(url,json={**body,'summary':'不同内容'}).status_code==409
    duplicate=client.post(url,json={**body,'request_id':'another'})
    assert duplicate.status_code==409 and duplicate.json()['details']['task_id']==row['id']
    assert [t['id'] for t in client.get('/api/v1/today/plan',params={'day':day}).json()['done']]==[row['id']]
    assert not client.get('/api/v1/today/plan').json()['done']
    created=client.get('/api/v1/workbench?view=created').json()['items'][0]
    assert created['recorded_by_self'] and created['completed_at']==day
    assert not client.get('/api/v1/workbench?view=review&phase=completed').json()['items']
    assert [t['id'] for t in client.get(TASKS,params={'mine':'true','status':'accepted'}).json()]==[row['id']]
    login('admin')
    for op in ('return_accepted','record_test','release','dispatch-test'):
        response=client.post(f"{TASKS}/{row['id']}/{op}",json={'expected_version':row['version'],
            **({} if op=='dispatch-test' else {'reason':'不能虚构','note':'不应成功'})})
        assert response.status_code==409, op
    with factory() as db:
        assert db.get(Task,row['id']).estimated_minutes==0 and 'estimated_minutes' not in row
        assert db.query(Task).count()==1 and not db.scalar(select(Delivery)) and not db.scalar(select(TaskReview))
        assert sorted(db.scalars(select(TaskEvent.action)))==['create','record_completed']


def test_brief_attributes_self_record_to_completion_day_and_preserves_earlier_snapshot(api_ctx):
    client,login,_,_=api_ctx
    login('alice')
    path='/api/v1/feature-04/project/'
    day=today()-timedelta(days=today().weekday()+1)
    args=dict(day=day.isoformat(),cadence='day')
    snapshot=client.post(path+'briefs',params=args).json()['id']
    row=client.post(TASKS+'/record-completed',json=completed(completed_on=day.isoformat())).json()
    for cadence in ('day','week','month'):
        result=client.get(path+'report',params={**args,'cadence':cadence}).json()
        item,=result['items']
        assert item['recorded_by_self'] and item['completed_at']==str(day)
        assert item['recorded_at']==row['created_at'] and not item['missing']
        assert not item['accepted_at'] and not result['standup']['accepted']
        assert result['standup']['recorded']==[row['number']]
    assert client.get(path+'report',params=dict(day=str(today()),cadence='day')).json()['items']==[]
    assert client.get(path+'briefs/'+snapshot).json()['items']==[]
    text=client.get(path+'download',params={**args,'fmt':'txt'}).text
    assert '本人补录' in text and '验收通过' not in text and '当天完成' in text
    english=client.get(path+'download',params={**args,'fmt':'txt','english':True}).text
    assert 'Self-recorded' in english and 'Accepted' not in english
    login('admin')
    assert not client.get(path+'report',params=args).json()['items']
    assert client.get(path+'report',params={**args,'team':True}).json()['items'][0]['recorded_by_self']


def test_reporting_detail_keeps_self_record_marker_in_daily_and_compact_views(api_ctx):
    client,login,_,_=api_ctx
    login('alice')
    day=(today()-timedelta(days=1)).isoformat()
    row=client.post(TASKS+'/record-completed',json=completed(completed_on=day)).json()
    login('admin')
    args=dict(team_id='team',date=day,report_type='team')
    data=client.post('/api/v1/reports/daily/generate',json=args).json()
    assert data['sections']['completed']==[row['id']] and not data['sections']['added']
    assert data['tasks'][0]['recorded_by_self']
    compact=client.get('/api/v1/reports/summary',params={'compact':True}).json()
    assert compact['tasks'][0]['recorded_by_self'] and not compact['tasks'][0]['accepted_at']


@pytest.mark.parametrize('fmt',['xlsx','docx'])
def test_export_distinguishes_self_recorded_work_from_reviewed_delivery(api_ctx,fmt):
    from io import BytesIO
    from docx import Document
    from openpyxl import load_workbook
    client,login,_,_=api_ctx
    login('alice')
    day=(today()-timedelta(days=1)).isoformat()
    row=client.post(TASKS+'/record-completed',json=completed(completed_on=day)).json()
    response=client.get('/api/v1/exports',params={'format':fmt,'task_id':row['id']})
    assert response.status_code==200,response.text
    stream=BytesIO(response.content)
    if fmt=='xlsx':
        sheet=load_workbook(stream)['任务明细']
        assert '本人补录' in sheet['D2'].value and '未经评审' in sheet['D2'].value
        assert sheet['J2'].value is None and sheet['S2'].value==day
    else:
        text='\n'.join(p.text for p in Document(stream).paragraphs)
        assert '本人补录' in text and '未经评审' in text and day in text
        assert '完成确认：' not in text


def test_record_only_requires_work_and_project_and_protects_existing_tasks(api_ctx):
    client, login, factory, _ = api_ctx
    original=todo(client,login,assignee_id='alice',title='整理客户验收反馈')
    url=TASKS+'/record-completed'
    existing=client.post(url,json=completed())
    assert existing.status_code==409 and existing.json()['details']['task_id']==original['id']
    body={**completed(),'title':'修复导出'}
    for invalid in ({'completed_on':(today()+timedelta(days=1)).isoformat()}, {'completed_on':'2026-02-30'},
                    {'assignee_id':'bob'}, {'title':'   '}, {'ai_execution_confirmed':True},
                    {'project_id':'secret'}, {'customer_id':'unknown'}, {'owner_team_id':'other'},
                    {'accepted_at':today().isoformat()}, {'request_id':''}):
        assert client.post(url,json={**body,**invalid}).status_code in (400,403,422), invalid
    row=client.post(url,json=body).json()
    assert row['recorded_by_self'] and row['completed_at']==today().isoformat()
    login('bob')
    assert client.get(f"{TASKS}/{row['id']}").status_code==404
    with factory() as db:
        assert db.query(Task).count()==2
        assert db.get(Task,original['id']).status=='todo'
        db.get(User,'alice').role='viewer'
        db.commit()
    login('alice')
    assert client.post(url,json=completed()).status_code==403


@pytest.mark.parametrize('operation', ['claim-start','submit-own'])
def test_one_step_self_service_is_atomic_idempotent_and_never_authorizes_ai(api_ctx, operation):
    client, login, factory, _ = api_ctx
    task=todo(client,login)
    assert {'claim_start','submit_own','claim'} <= set(task['allowed_actions'])
    extra={'summary':'已修复导出并验证新文件'} if operation=='submit-own' else {}
    stale=call(client,task,operation,expected_version=task['version']+1,**extra)
    assert stale.status_code==409 and stale.json()['code']=='VERSION_CONFLICT'
    result=call(client,task,operation,**extra)
    assert result.status_code==200, result.text
    row=result.json()
    assert row['assignee_id']=='alice' and not row['ai_execution_confirmed']
    assert row['status']==('pending_review' if extra else 'in_progress') and not row['accepted_at']
    assert call(client,task,operation,**extra).json()['version']==row['version']
    with factory() as db:
        assert db.query(Delivery).count()==int(bool(extra))
        assert sorted(db.scalars(select(TaskEvent.action)))==['claim','create','publish','start']+(['submit'] if extra else [])


def test_submit_own_rolls_back_claim_and_start_on_file_or_dependency_failure(api_ctx):
    client, login, factory, _ = api_ctx
    task=todo(client,login,require_file=True)
    result=call(client,task,'submit-own',summary='漏了附件')
    assert result.json()['code']=='REQUIRED_FILE_MISSING'
    child=todo(client,login,dependency_ids=[task['id']],title='继续导出测试')
    assert child['dependency_blocked'] and 'claim_start' not in child['allowed_actions']
    assigned_child=todo(client,login,dependency_ids=[task['id']],assignee_id='alice',title='还不能做')
    waiting=client.get('/api/v1/today/plan').json()['waiting'][0]
    assert waiting['id']==assigned_child['id'] and waiting['dependency_blocked']
    for name in ('claim-start','submit-own'):
        args={'summary':'仍有前置'} if name=='submit-own' else {}
        assert call(client,child,name,**args).json()['code']=='DEPENDENCY_BLOCKED'
    with factory() as db:
        assert all(not t.assignee_id and t.status=='todo' for t in db.scalars(select(Task).where(
            Task.id.in_([task['id'],child['id']]))))
        assert not db.scalar(select(TaskEvent).where(TaskEvent.action.in_(['claim','start','submit'])))


def test_unassigned_submission_attaches_only_personal_files_on_success(api_ctx):
    from task_center.models import File
    client, login, factory, _ = api_ctx
    task = todo(client,login,require_file=True)
    def staged(kind='output'):
        res=client.post('/api/v1/files',files={'file':('result.txt',b'done','text/plain')},data={'kind':kind})
        assert res.status_code==200, res.text
        return res.json()['id']
    mine=staged()
    source=staged('source')
    login('bob')
    other=staged()
    login('alice')
    assert client.post('/api/v1/files',files={'file':('result.txt',b'done')},
                       data={'kind':'output','task_id':task['id']}).status_code==404
    for invalid in ([mine,source],[mine,other],[mine,mine],['does-not-exist']):
        assert call(client,task,'submit-own',summary='真实交付',file_ids=invalid).status_code in (400,422)
    assert call(client,task,'submit-own',summary='真实交付',file_ids=[mine],links=['invalid']).status_code==400
    with factory() as db:
        assert db.get(Task,task['id']).assignee_id is None
        assert not db.get(File,mine).task_id
    for _ in range(2):
        submitted=call(client,task,'submit-own',summary='真实交付',file_ids=[mine])
        assert submitted.status_code==200 and submitted.json()['status']=='pending_review', submitted.text
    new=todo(client,login,title='不允许移用其他任务的文件')
    assert call(client,new,'submit-own',summary='试用其他单',file_ids=[mine]).status_code in (400,422)
    with factory() as db:
        assert db.get(File,mine).task_id==task['id']
        assert not db.get(File,other).task_id
        assert db.query(Delivery).one().file_ids==[mine]


def test_unblock_clears_outdated_eta_and_restores_personal_submission(api_ctx):
    client,login,_,_=api_ctx
    task=todo(client,login,assignee_id='alice')
    blocked=action(client,task,'progress',progress=40,blocked_reason='等样表',
                   blocked_until=(today()+timedelta(days=1)).isoformat())
    assert 'submit_own' not in blocked['allowed_actions']
    assert client.get('/api/v1/today/plan').json()['waiting'][0]['blocked_reason']=='等样表'
    resumed=action(client,blocked,'progress',blocked_reason='')
    assert not resumed['blocked_until'] and resumed['progress']==40
    assert 'submit_own' in resumed['allowed_actions']
    assert call(client,resumed,'submit-own',summary='已补齐').json()['status']=='pending_review'


def test_submit_own_checks_executor_and_keeps_designated_reviewer(api_ctx):
    client, login, factory, _ = api_ctx
    task=todo(client,login,assignee_id='alice')
    login('admin')
    assert call(client,task,'submit-own',summary='不能代交').status_code==403
    login('alice')
    assert 'submit_own' in task['allowed_actions'] and 'claim_start' not in task['allowed_actions']
    delivered=call(client,task,'submit-own',summary='完成导出需求').json()
    assert delivered['status']=='pending_review' and delivered['acceptor_id']=='bob'
    assert not delivered['ai_execution_confirmed']
    login('bob')
    assert action(client,delivered,'accept')['accepted_at']


def test_personal_submission_does_not_take_over_a_running_agent(mcp_db):
    from test_mcp import published_task
    from test_devices import call as dispatch
    from test_platform_review import session
    row=published_task(mcp_db)
    lease=dispatch(mcp_db['token'],'claim_task',task_id=row['id'],expected_version=row['version'])
    client=session('alice')
    current=client.get(f"{TASKS}/{row['id']}").json()
    assert current['version']==lease['version'] and current['execution_reserved']
    assert 'submit_own' not in current['allowed_actions']
    plan=client.get('/api/v1/today/plan').json()
    assert not plan['running'] and plan['waiting'][0]['execution_reserved']
    assert not plan['waiting'][0].get('can_progress')
    result=call(client,current,'submit-own',summary='不会覆盖正在执行的任务')
    assert result.status_code==409 and result.json()['code']=='EXECUTION_RESERVED'


def test_my_list_can_include_only_visible_open_claims_and_unattended_is_personal(api_ctx):
    client,login,_,_=api_ctx
    task=todo(client,login)
    mine=todo(client,login,assignee_id='alice',title='自己办')
    todo(client,login,assignee_id='bob',title='不要混入')
    assert [r['id'] for r in client.get(TASKS+'?mine=true').json()]==[mine['id']]
    assert {r['id'] for r in client.get(TASKS+'?mine=true&include_unassigned=true').json()}=={mine['id'],task['id']}
    board=client.get('/api/v1/workbench?view=execute').json()['items']
    assert len(board)==1 and board[0]['handling']=='personal' and not board[0]['gaps']
    assert board[0]['phase']=='missing'  # 旧订阅协议的阶段值保持兼容，办理方式单独表达。
    plan=client.get('/api/v1/today/plan').json()
    assert plan['running'][0]['can_submit_own'] and plan['running'][0]['handling']=='personal'
    diagnostic=client.get('/api/v1/automation').json()['tasks'][0]
    assert diagnostic['handling']=='personal' and diagnostic['gaps']  # 仅用于展开 AI 设置


def test_personal_holds_stop_at_the_next_submission_without_leaking_notes(api_ctx):
    client, login, _, _ = api_ctx
    task = todo(client, login, assignee_id='alice', acceptor_id='alice')
    def plan():
        return client.get('/api/v1/today/plan').json()
    def hold(key, **values):
        current = plan()
        response = client.post('/api/v1/today/preferences', json={
            'request_id': key, 'version': current['version'], 'day': current['day'],
            'task_id': task['id'], **values})
        assert response.is_success, response.text

    hold('ask-sample', waiting='私人备注', defer_until=(today()+timedelta(days=1)).isoformat())
    assert plan()['later'][0]['waiting']=='私人备注'
    personal = client.get(TASKS, params={'personal_plan':'true'}).json()[0]
    assert personal.get('plan_hold') and '私人备注' not in str(personal)
    assert personal['plan_hold_kind']=='later'
    assert 'plan_hold' not in client.get(TASKS).json()[0]
    assert 'plan_hold_kind' not in client.get(TASKS).json()[0]
    login('admin')
    assert 'plan_hold' not in client.get(TASKS, params={'personal_plan':'true'}).json()[0]
    login('alice')
    sent = call(client, task, 'submit-own', summary='已拿到样表').json()
    current = plan()
    assert not current['later'] and not current['waiting']
    assert current['review'][0]['latest_delivery_at']==sent['latest_delivery_at']
    assert not current['review'][0].get('waiting')
    hold('wait-review', waiting='请别人协助复核')
    assert plan()['waiting'][0]['waiting']=='请别人协助复核'
    waiting = client.get(TASKS, params={'personal_plan':'true'}).json()[0]
    assert waiting['plan_hold_kind']=='waiting' and '请别人协助复核' not in str(waiting)
    returned = action(client, sent, 'reject', reason='需要补充附件')
    assert plan()['running'][0]['id']==returned['id']
    assert not plan()['running'][0].get('waiting')
    assert 'plan_hold' not in client.get(TASKS, params={'personal_plan':'true'}).json()[0]


def test_waiting_rows_identify_review_and_keep_independent_work_available(api_ctx):
    client, login, _, _ = api_ctx
    first = todo(client, login, assignee_id='alice', title='等待客户样表')
    later = todo(client, login, assignee_id='alice', title='比对客户样表', dependency_ids=[first['id']])
    free = todo(client, login, assignee_id='alice', title='整理操作手册')
    eta=(today()+timedelta(days=1)).isoformat()
    blocked=action(client, first, 'progress', progress=20, blocked_reason='等样表', blocked_until=eta)
    plan=client.get('/api/v1/today/plan').json()
    rows={row['id']:row for row in plan['waiting']}
    assert [item['id'] for item in plan['running']]==[free['id']]
    assert rows[first['id']].get('blocked_until')==eta and rows[later['id']]['dependency_blocked']
    assert not rows[later['id']].get('can_start')
    resumed=action(client, blocked, 'progress', blocked_reason='')
    sent=call(client, resumed, 'submit-own', summary='整理完毕').json()
    waiting=client.get('/api/v1/today/plan').json()['waiting']
    row=next(row for row in waiting if row['id']==first['id'])
    assert row['acceptor_id']=='bob' and row['latest_delivery_at']==sent['latest_delivery_at']
    login('bob')
    action(client, sent, 'accept')
    login('alice')
    plan=client.get('/api/v1/today/plan').json()
    assert {item['id'] for item in plan['running']}=={free['id'],later['id']}
    assert not plan['waiting']


def test_personal_brief_uses_completion_not_last_edit_for_both_sides(api_ctx):
    client, login, factory, _ = api_ctx
    historic = todo(client, login, assignee_id='alice', title='旧台账记录')
    reviewed = todo(client, login, assignee_id='alice', title='有验收结果')
    sent = call(client, reviewed, 'submit-own', summary='已比对').json()
    login('bob')
    action(client, sent, 'accept')
    yesterday = (today()-timedelta(days=1)).isoformat()
    with factory() as db:
        row = db.get(Task, historic['id'])
        row.status = 'accepted'
        row.completed_at = yesterday
        row.accepted_at = None
        db.commit()
    for member in ('bob', 'alice'):
        login(member)
        done = client.get('/api/v1/today/plan').json()['done']
        assert [item['id'] for item in done]==[reviewed['id']]
        assert done[0]['review_confirmed'] is True
        old, = client.get('/api/v1/today/plan', params={'day':yesterday}).json()['done']
        assert old['id']==historic['id'] and old['review_confirmed'] is False


def test_old_planning_form_cannot_hide_a_new_review(api_ctx):
    client, login, _, _ = api_ctx
    task=todo(client, login, assignee_id='alice', acceptor_id='alice')
    stale=dict(day=today().isoformat(), task_id=task['id'], task_version=task['version'], version=0,
               request_id='stale-wait', waiting='需要先问客户')
    assert call(client, task, 'submit-own', summary='客户已确认').is_success
    response=client.post('/api/v1/today/preferences', json=stale)
    assert response.status_code==409 and response.json()['code']=='VERSION_CONFLICT'
    plan=client.get('/api/v1/today/plan').json()
    assert plan['version']==0 and plan['review'][0]['id']==task['id'] and not plan['waiting']


def test_dependencies_show_only_currently_visible_task_titles(api_ctx):
    client, login, _, _=api_ctx
    visible=todo(client, login, title='核对客户样表', assignee_id='alice')
    login('admin')
    hidden=action(client, draft(client, title='内部预算明细', assignee_id='bob', acceptor_id='admin').json(), 'publish')
    child=todo(client, login, title='整理字段对应表', assignee_id='alice',
               dependency_ids=[visible['id'],hidden['id']])
    assert child['dependency_blocked'] and not child['related_tasks']
    assert child['dependency_tasks']==[{k:visible[k] for k in ('id','number','type','title','status')}]
    assert child['dependency_ids']==[visible['id']] and child['has_hidden_dependencies']
    assert hidden['title'] not in str(child) and hidden['id'] not in str(child)
    listed=client.get(TASKS,params={'q':child['title']}).json()
    assert len(listed)==1 and listed[0]['dependency_ids']==[visible['id']]
    assert listed[0]['dependency_blocked'] and listed[0]['has_hidden_dependencies']
    assert hidden['id'] not in str(listed)
    login('admin')
    view=client.get(TASKS+'/'+child['id']).json()
    assert {r['id'] for r in view['dependency_tasks']}=={visible['id'],hidden['id']}
    assert not view.get('has_hidden_dependencies')


def test_edit_of_a_draft_with_a_hidden_prerequisite_does_not_drop_the_relation(api_ctx):
    client,login,_,_=api_ctx
    login('admin')
    private=action(client,draft(client,title='内部审核',assignee_id='bob',acceptor_id='admin').json(),'publish')
    link=draft(client,owner_ids=['alice'],title='发出对账单',dependency_ids=[private['id']]).json()
    url=TASKS+'/'+link['id']
    login('alice')
    mine=client.get(url).json()
    assert mine['dependency_ids']==[] and mine['has_hidden_dependencies']
    modified=client.patch(url,json={'expected_version':mine['version'],'title':'发给客户','dependency_ids':[]})
    assert modified.status_code==200 and modified.json()['has_hidden_dependencies']
    other=draft(client,title='更新模板').json()
    replacement=client.patch(url,json={'expected_version':modified.json()['version'],'dependency_ids':[other['id']]})
    assert replacement.status_code==403
    login('admin')
    stored=client.get(url).json()
    assert stored['dependency_ids']==[private['id']] and stored['title']=='发给客户'


def test_hidden_prerequisite_still_controls_eligibility_in_all_views(api_ctx):
    from task_center.core.security import principal_for_user
    from task_center.inbox import get_notifications
    from task_center.team_flow import build_team_flow
    client,login,factory,_=api_ctx
    login('admin')
    parent=action(client,draft(client,title='内部审核',assignee_id='bob',acceptor_id='admin').json(),'publish')
    child=todo(client,login,assignee_id='alice',title='发出对账单',dependency_ids=[parent['id']])
    def check(blocked):
        login('alice')
        row=client.get(TASKS+'/'+child['id']).json()
        assert row['has_hidden_dependencies'] and row['dependency_ids']==[] and not row.get('dependency_tasks')
        assert row['dependency_blocked'] is blocked and parent['id'] not in str(row)
        assert ('submit_own' in row['allowed_actions']) is not blocked
        with factory() as db:
            me=principal_for_user(db.get(User,'alice'))
            graph=build_team_flow(db,me,task_id=child['id'])
            assert parent['id'] not in str(graph)
            messages = get_notifications(db, me)['items']
            assert parent['id'] not in str(messages) and parent['title'] not in str(messages)
            assert any(m['task_id'] == child['id'] and m['kind'] == 'blocked' for m in messages) is blocked
            node,=graph['nodes']
            assert node['blocked'] is blocked
        plan=client.get('/api/v1/today/plan').json()
        assert [r['id'] for r in plan['waiting' if blocked else 'running']]==[child['id']]
    check(True)
    login('bob')
    sent=action(client,action(client,parent,'start'),'submit',summary='已核对')
    check(True)
    login('admin')
    action(client,sent,'accept')
    check(False)


@pytest.mark.parametrize('submitted', [False, True])
def test_reopened_prerequisite_pauses_dependent_delivery_or_acceptance_until_reapproved(api_ctx, submitted):
    from test_test_dispatch import finished
    client,login,_,_=api_ctx
    parent,delivery=finished(client,login,'requirement')
    child=todo(client,login,title='按已确认口径导出',assignee_id='alice',acceptor_id='alice',dependency_ids=[parent['id']])
    child=action(client,child,'start')
    if submitted:
        child=action(client,child,'submit',summary='已实现')
    target='accept' if submitted else 'submit'
    login('admin')
    reopened=action(client,parent,'return_accepted',delivery_id=delivery['id'],reason='需核对口径')
    login('alice')
    url=TASKS+'/'+child['id']
    blocked=client.get(url).json()
    assert blocked['dependency_blocked'] and target not in blocked['allowed_actions']
    assert child['id'] in {r['id'] for r in client.get('/api/v1/today/plan').json()['waiting']}
    args={} if submitted else {'summary':'已实现'}
    attempt=client.post(url+'/'+target,json={'expected_version':child['version'],**args})
    assert attempt.status_code==409 and 'DEPENDENCY_BLOCKED' in attempt.text
    assert client.get(url).json()['version']==child['version']
    corrected=action(client,reopened,'submit',summary='口径确认无误')
    login('admin')
    action(client,corrected,'accept')
    login('alice')
    resumed=client.get(url).json()
    assert not resumed['dependency_blocked'] and target in resumed['allowed_actions']
    assert action(client,resumed,target,**args)['status']==('accepted' if submitted else 'pending_review')


def test_prerequisite_access_is_batched_for_list_and_detail(api_ctx):
    from task_center.core.security import principal_for_user
    from task_center.models import TaskDependency
    from task_center.services import TaskService
    from test_report_query_budget import statements
    client,login,factory,_=api_ctx
    child=todo(client,login,title='清单汇总',assignee_id='alice')
    counts=[]
    with factory() as db:
        service=TaskService(db,principal_for_user(db.get(User,'alice')))
        for size in (1,12):
            for index in range(0 if size==1 else 1,size):
                ident=f'prerequisite-{index}'
                db.add(Task(id=ident,number=ident,title='处理明细',status='todo',project_id='project',
                            owner_team_id='team',assignee_id='alice',acceptor_id='admin',created_by='admin'))
                db.flush()
                db.add(TaskDependency(task_id=child['id'],depends_on_id=ident))
            db.commit()
            db.expire_all()
            with statements(db) as listing:
                row,=service.list_tasks({'q':'清单汇总'})
            assert len(row['dependency_ids'])==size
            db.expire_all()
            with statements(db) as detail:
                opened=service.get_task(child['id'],include_prerequisites=True)
            assert len(opened['dependency_tasks'])==size
            counts.append((len(listing),len(detail)))
    assert counts[0]==counts[1]
