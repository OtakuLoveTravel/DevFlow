from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
from sqlalchemy import select,func
from test_extended import ext_ctx,ext_draft
from task_center.models import Task,TaskCollaborator
from task_center.core.security import principal_for_user,Principal
from task_center.core.errors import AppError
from task_center.services import TaskService
from task_center.integrations.records import Notification


def test_draft_reassign_multiple_executors_preserves_status_no_notification(ext_ctx):
 db,admin,alice,bob,*_=ext_ctx;task=ext_draft(db,admin);service=TaskService(db,principal_for_user(admin))
 result=service.action(task['id'],'reassign',{'assignee_id':alice.id,'collaborator_ids':[bob.id],'reason':'共同执行','expected_version':task['version']})
 assert result['status']=='draft' and result['collaborator_ids']==[bob.id]
 assert db.scalar(select(func.count()).select_from(Notification))==0
 service.action(task['id'],'publish',{'expected_version':result['version']})
 assert task['id'] in {t['id'] for t in TaskService(db,principal_for_user(bob)).list_tasks({'mine':True})}


def test_reassign_multiple_invalid_member_and_version_do_not_change_relations(ext_ctx):
 db,admin,alice,bob,*_=ext_ctx;task=ext_draft(db,admin);row=db.get(Task,task['id']);row.status='todo';db.commit();service=TaskService(db,principal_for_user(admin))
 for extra in [{'collaborator_ids':['missing'],'expected_version':row.version},{'collaborator_ids':[bob.id],'expected_version':0}]:
  with pytest.raises(AppError):service.action(row.id,'reassign',{'assignee_id':alice.id,'reason':'共同处理',**extra})
  db.rollback();assert list(db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==row.id)))==[]


def test_agent_creation_defaults_start_to_creation_day_and_acceptor_to_first_owner(ext_ctx):
 db,admin,alice,*_=ext_ctx;actor=Principal(admin.id,admin.role,admin.name,agent_id='test-agent',scopes=['tasks:create'],project_ids=['project']);service=TaskService(db,actor)
 result=service.create_task({'title':'Agent默认值','project_id':'project','owner_team_id':'team','owner_ids':[alice.id]})
 assert result['start_date']==datetime.fromisoformat(result['created_at']).astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
 assert result['acceptor_id']==alice.id and result['status']=='draft'


def test_inactive_secondary_executor_rejected_and_assignment_unchanged(ext_ctx):
 db,admin,alice,bob,*_=ext_ctx;task=ext_draft(db,admin);bob.active=False;db.commit();service=TaskService(db,principal_for_user(admin))
 with pytest.raises(AppError) as error:service.action(task['id'],'reassign',{'assignee_id':alice.id,'collaborator_ids':[bob.id],'reason':'共同执行','expected_version':task['version']})
 assert error.value.code=='VALIDATION_ERROR'
 db.rollback();assert db.get(Task,task['id']).version==task['version']
 assert list(db.scalars(select(TaskCollaborator.user_id).where(TaskCollaborator.task_id==task['id'])))==[]
