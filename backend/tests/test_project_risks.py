from datetime import date

from task_center.execution_records import StepEvent
from task_center.integrations.project_risks import risks
from task_center.models import Project, Task, TaskEvent
from test_feature04 import ctx, ext_ctx, f

DAY = date(2026,12,16)


def test_rules_samples_and_partial_scope(ctx):
    db,admin,alice=ctx
    task=db.get(Task,'t')
    task.blocked_reason='等待输入'
    db.add_all([Task(id='late',number='DF-43',title='hidden',status='accepted',assignee_id='bob',
        project_id='project',owner_team_id='team',created_by='admin',due_date='2026-12-11',
        accepted_at='2026-12-11T15:59:00Z',created_at='2026-12-01T00:00:00Z'),
        Task(id='held',number='DF-44',title='paused',status='paused',assignee_id='alice',
        project_id='project',owner_team_id='team',created_by='admin',due_date='2026-12-10')])
    db.flush()
    for key,action,d in [('t','reject',9),('t','reject',11),('late','publish',10),('late','accept',11)]:
        db.add(TaskEvent(task_id=key,actor_id='admin',action=action,created_at=f'2026-12-{d:02d}T00:00:00Z'))
    db.commit()
    result=risks(db,admin,'project',DAY)
    for metric in ('rework','first_pass','on_time'):
        assert result['metrics'][metric]['value']==50
        assert result['metrics'][metric]['total']==2
    assert result['metrics']['cycle_hours']['total']==1
    assert result['metrics']['blocked_hours']['value'] is None
    assert {r['rule'] for r in result['items']}=={'blocked','failure','overdue'}
    member=risks(db,alice,'project',DAY)
    assert not member['complete'] and member['tasks']=={'t':'DF-42'}
    f.configure(f.Rule(rule='blocked',disabled=True,task_id='t',version=1),'project',admin,db)
    f.configure(f.Rule(rule='failure',disabled=True),'project',admin,db)
    assert [r['rule'] for r in risks(db,admin,'project',DAY)['items'] if not r['dismissed']]==['overdue']
    db.get(Project,'project').status='paused'
    db.commit()
    empty=risks(db,admin,'project',DAY)
    assert not empty['items'] and all(m['value'] is None for m in empty['metrics'].values())


def test_week_capacity_backlog_and_attempts(ctx):
    db,admin,alice=ctx
    task=db.get(Task,'t')
    task.due_date='2026-12-20'
    task.estimated_minutes=2500
    for i,kind in enumerate(['running','failed','succeeded']):
        db.add(StepEvent(task_id='t',user_id='alice',credential_id='x',request_id=str(i),
            attempt_id='a' if i<2 else 'b',step_id='s',session_alias='alias',kind=kind,summary='',
            occurred_at=f'2026-12-10T0{i}:00:00Z'))
    db.commit()
    for i,kind in enumerate(['block','unblock','intervention','case']):
        f.record(f.ActivityInput(event_id=str(i),task_id='t',kind=kind,evidence_ref='a',
                 occurred_at=f'2026-12-10T0{i}:00:00Z'),'project',alice,db)
    result=risks(db,admin,'project',DAY)
    assert result['metrics']['ai_completed']['value']==50
    assert result['metrics']['intervention']['value']==50
    assert result['metrics']['case_reuse']['value']==100
    assert result['metrics']['blocked_hours']['value']==1
    assert result['items'][0]['rule']=='overload'
    task.due_date='2026-12-21'
    db.commit()
    assert not risks(db,admin,'project',DAY)['items']
    task.status='pending_review'
    db.add(TaskEvent(task_id='t',actor_id='alice',action='submit',created_at='2026-12-01T09:00:00Z'))
    db.commit()
    assert risks(db,admin,'project',DAY)['items'][0]['rule']=='backlog'


def test_daily_plans_and_acceptances_are_independent(ctx):
    db,admin,_=ctx
    task=db.get(Task,'t')
    task.due_date='2026-12-15'
    task.status='accepted'
    task.accepted_at='2026-12-15T16:00:00Z'
    db.commit()
    assert risks(db,admin,'project',DAY)['day_complete']==['t']
    before=risks(db,admin,'project',date(2026,12,15))
    assert before['day_planned']==['t'] and before['day_complete']==[]


def test_delay_and_capacity_visibility(ctx):
    db, admin, alice = ctx
    task = db.get(Task,'t')
    task.due_date = '2026-12-18'
    task.blocked_reason = '供应方未答复'
    task.blocked_until = '2026-12-19'
    db.commit()
    result = risks(db,admin,'project',DAY)
    delay, = [r for r in result['items'] if r['rule']=='delay']
    assert delay['basis'] == {'blocked_until':'2026-12-19','due_date':'2026-12-18'}
    assert delay['source'] == 'blocked_until' and delay['owner']
    assert result['workloads'][0]['missing'] == 1 and result['workloads'][0]['task_ids']==['t']
    assert result['workloads'][0]['utilization'] is None
    task.estimated_minutes = 1200
    task.blocked_until = '2026-12-18'
    db.commit()
    assert risks(db,admin,'project',DAY)['workloads'][0]['utilization'] == 50
    assert not [r for r in risks(db,alice,'project',DAY)['items'] if r['rule']=='delay']
    assert risks(db,alice,'project',DAY)['workloads'][0]['utilization'] is None


def test_blocked_clock_from_confirmed_transition(ctx):
    db, admin, _=ctx
    task = db.get(Task, 't')
    task.blocked_reason='等待排查'
    for hour, state in ((1,False),(2,True),(3,True)):
        db.add(TaskEvent(task_id='t',actor_id='alice',action='progress',
                         created_at=f'2026-12-10T0{hour}:00:00Z',details={'office_after':{'blocked':state}}))
    db.commit()
    risk=next(r for r in risks(db,admin,'project',DAY)['items'] if r['rule']=='blocked')
    assert risk['at']=='2026-12-10T02:00:00Z'
    task.blocked_reason=''
    db.add(TaskEvent(task_id='t',actor_id='alice',action='progress',created_at='2026-12-10T04:00:00Z',
                     details={'office_after':{'blocked':False}}))
    db.commit()
    assert risks(db,admin,'project',DAY)['metrics']['blocked_hours']['value']==2
