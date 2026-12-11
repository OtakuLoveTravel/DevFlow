import pytest
from sqlalchemy import select,func
from test_api import api_ctx,make_task
from task_center.models import Task,AuditEvent,User
from task_center.core.security import Principal
from task_center.services import TaskService
from task_center.core.errors import AppError

def batch(c,action,*tasks):return c.post('/api/v1/tasks/batch-drafts',json={'action':action,'tasks':[{'id':t['id'],'expected_version':t['version']} for t in tasks]})

def test_normal_drafts_stay_visible_recycled_can_restore_without_deleting_rows(api_ctx):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c);b=make_task(c)
 assert {r['id'] for r in c.get('/api/v1/tasks').json()}=={a['id'],b['id']}
 result=batch(c,'discard',a);assert result.status_code==200,result.text
 assert [r['id'] for r in c.get('/api/v1/tasks').json()]==[b['id']]
 deleted=c.get('/api/v1/tasks/recycled-drafts').json();assert [r['id'] for r in deleted]==[a['id']]
 assert batch(c,'discard',a).status_code==409
 assert batch(c,'restore',deleted[0]).status_code==200
 assert len(c.get('/api/v1/tasks').json())==2
 with factory() as db:
  assert db.scalar(select(func.count()).select_from(Task))==2 and not db.get(Task,a['id']).fields.get('_discarded_draft')
  assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action.in_(['task.discard_draft','task.restore_draft'])))==2

def test_batch_bad_version_or_published_task_rolls_back_all(api_ctx):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c);b=make_task(c)
 assert batch(c,'discard',a,{**b,'version':b['version']+1}).status_code==409
 with factory() as db:assert db.get(Task,a['id']).version==a['version'] and db.get(Task,a['id']).status=='draft'
 assert c.post('/api/v1/tasks/'+b['id']+'/publish',json={'expected_version':b['version']}).status_code==200
 b=c.get('/api/v1/tasks/'+b['id']).json();assert batch(c,'discard',a,b).status_code==409
 with factory() as db:assert db.get(Task,a['id']).status=='draft'
 for payload in ({'action':'discard','tasks':[]},{'action':'discard','tasks':[{'id':a['id'],'expected_version':True}]},{'action':'discard','tasks':[{'id':a['id'],'expected_version':1}]*101}):assert c.post('/api/v1/tasks/batch-drafts',json=payload).status_code==422

def test_non_manager_cross_project_and_agent_are_denied(api_ctx):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c);login('alice');assert batch(c,'discard',a).status_code in (403,404);assert c.get('/api/v1/tasks/recycled-drafts').status_code==403
 login('admin')
 with factory() as db:
  agent=Principal('admin','admin','admin',agent_id='agent',project_ids=['project'],scopes=['tasks:create'])
  with pytest.raises(AppError) as denied:TaskService(db,agent).action(a['id'],'discard_draft',{'expected_version':a['version']})
  assert denied.value.status==403
  db.get(Task,a['id']).project_id='secret';db.get(User,'admin').role='manager';db.commit()
 assert batch(c,'discard',a).status_code in (403,404)

def test_marker_injection_and_normal_cancellation_cannot_restore(api_ctx):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c)
 assert c.post('/api/v1/tasks',json={'title':'伪造','project_id':'project','owner_team_id':'team','fields':{'_discarded_draft':True}}).status_code==409
 for marker in (None,False,True,1):assert c.patch('/api/v1/tasks/'+a['id'],json={'expected_version':a['version'],'fields':{'_discarded_draft':marker}}).status_code==409
 with factory() as db:db.get(Task,a['id']).status='cancelled';db.commit()
 assert c.get('/api/v1/tasks/recycled-drafts').json()==[] and batch(c,'restore',a).status_code==409


def test_mid_batch_failure_rolls_back_changes_and_events(api_ctx,monkeypatch):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c);b=make_task(c);original=TaskService.action;calls=[0]
 def fail_second(self,*args,**kwargs):
  result=original(self,*args,**kwargs);calls[0]+=1
  if calls[0]==2:raise AppError('TEST_FAILURE','模拟中途失败',409)
  return result
 monkeypatch.setattr(TaskService,'action',fail_second)
 assert batch(c,'discard',a,b).status_code==409
 with factory() as db:
  for before in (a,b):assert db.get(Task,before['id']).status=='draft' and db.get(Task,before['id']).version==before['version']
  assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action=='task.discard_draft'))==0


def test_recycled_draft_not_readable_by_member_or_agent(api_ctx):
 c,login,factory,_=api_ctx;login('admin');a=make_task(c);assert batch(c,'discard',a).status_code==200;login('alice');assert c.get('/api/v1/tasks/'+a['id']).status_code==404
 with factory() as db:
  agent=Principal('admin','admin','admin',agent_id='agent',project_ids=['project'],scopes=['tasks:read'])
  assert TaskService(db,agent).list_tasks()==[]
  with pytest.raises(AppError) as denied:TaskService(db,agent).get_task(a['id'])
  assert denied.value.status==404
