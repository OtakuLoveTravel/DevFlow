"""G12 新提交即使和旧台账摘要同文也是真实交付。"""
from io import BytesIO

from openpyxl import load_workbook
import pytest
from sqlalchemy import select

from task_center.api import patch_user
from task_center.core.security import principal_for_user
from task_center.inbox import get_notifications
from task_center.integrations.reporting import weekly_roles
from task_center.knowledge import accepted_delivery
from task_center.models import ARCHIVED_DELIVERY, Delivery, Task, TaskEvent, User
from task_center.services import TaskService
from task_center.team_flow import build_team_flow
from test_api import api_ctx
from test_rule_f07 import record, reports
from test_rule_f08 import notices
from test_rule_f11 import assigned, current, retain
from test_rule_g02 import imported, decide
from test_rule_g11 import snapshot
from test_rule_r04 import downgrade
from test_ticket_workflow import TASKS, action


@pytest.mark.parametrize('text',[ARCHIVED_DELIVERY,ARCHIVED_DELIVERY+' 补充附件','普通交付'])
@pytest.mark.parametrize('mode',['proxy','direct'])
def test_structured_delivery_checkpoint_review_and_report(api_ctx,text,mode):
    c,login,factory,_=api_ctx
    login('admin')
    task=assigned(c)
    login('bob' if mode=='proxy' else 'alice')
    args=dict(record_for=record) if mode=='proxy' else {}
    sent=action(c,task,'submit-own',request_id='g12-submission',summary=text,**args)
    login('admin')
    delivery,=c.get(TASKS+'/'+sent['id']+'/deliveries').json()
    assert delivery['attribution']['mode']==mode and delivery['summary']==text
    assert notices(factory,task)[0]['delivery_id']==delivery['id']
    paused=action(c,sent,'pause',reason='等待确认')
    downgrade(c)
    assert not notices(factory,task)
    row=action(c,paused,'resume')
    assert row['handover_delivery_id']==delivery['id']
    kept=action(c,row,'retain_delivery',**retain(row))
    done=action(c,kept,'accept',delivery_id=delivery['id'],attribution_confirmed=True)
    with factory() as db:
        assert accepted_delivery(db,task['id']).id==delivery['id']
        events=build_team_flow(db,principal_for_user(db.get(User,'admin')))['handoffs']
        assert [event['id'] for event in events if event['id']==delivery['id']]==[delivery['id']]
    report=reports(factory,done)
    assert report['weekly_totals']['completed']==1
    if mode=='proxy':
        bob=next(r for r in report['member_analysis'] if r['user_id']=='bob')
        assert bob['contribution_counts']==dict(primary=0,participant=0,record_only=1)
        fixed,args=snapshot(c,login,'personal',done)
        assert fixed['stage']['totals']['completed']==0
        export=c.get('/api/v1/reports/stage/export',params=dict(args,format='xlsx'))
        assert export.is_success
        sheet=load_workbook(BytesIO(export.content),read_only=True)
        assert any(row[:4]==('bob',0,0,1) for row in sheet.active.values)
        sheet.close()


@pytest.mark.parametrize('legacy',[True,False])
def test_workbook_archive_remains_evidence_only(tmp_path,legacy):
    db,admin,reviewer,row=imported(tmp_path,'staffed',True)
    with db:
        key=row['id']
        delivery=db.scalar(select(Delivery).filter_by(task_id=key))
        if legacy:
            delivery.attribution=None
            db.commit()
        else:
            assert delivery.attribution=={'mode':'archive'}
        person=db.get(Task,key).assignee_id
        assert person
        patch_user(person,dict(role='viewer'),admin,db)
        info=TaskService(db,admin).get_task(key)
        assert 'retain_delivery' not in info['allowed_actions']
        assert not db.scalar(select(TaskEvent.id).filter_by(task_id=key,action='handover_checkpoint'))
        item=next(m for m in get_notifications(db,reviewer)['items'] if m['task_id']==key)
        assert 'delivery_id' not in item
        assert decide(TaskService(db,reviewer),info,'reject',reason='请提供新材料')['status']=='in_progress'


@pytest.mark.parametrize('version,mode,summary,live',[
    (1,None,ARCHIVED_DELIVERY,False),(1,None,'旧版工作',True),(2,None,ARCHIVED_DELIVERY,True),
    (1,'direct',ARCHIVED_DELIVERY,True),(1,'proxy',ARCHIVED_DELIVERY,True),
    (1,'archive','旧材料',False)])
def test_sql_and_snapshot_classification_match(api_ctx,version,mode,summary,live):
    from task_center.delivery_origin import archived, archived_sql
    c,login,factory,_=api_ctx
    login('admin')
    task=assigned(c)
    with factory() as db:
        values=dict(version=version,summary=summary,attribution=dict(mode=mode) if mode else None)
        row=Delivery(**values,task_id=task['id'],created_by='admin')
        db.add(row)
        db.commit()
        assert archived(row)==archived(values)==(not live)
        assert bool(db.scalar(select(Delivery.id).where(Delivery.id==row.id,archived_sql())))== (not live)
    if not mode:
        active,recorded=weekly_roles(dict(deliveries=[dict(**values,created_by='admin',created_at='2020-01-01')]),
                                    '2020-01-01','2020-01-08')
        assert recorded==set() and active==({'admin'} if live else set())
