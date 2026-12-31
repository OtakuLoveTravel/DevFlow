"""G03 返工须先指定主办，普通送验与本人办理一致。"""
import pytest
from sqlalchemy import select
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import Delivery, Task, TaskEvent, User
from task_center.personal_work import SubmitOwn, handle_own
from task_center.services import TaskService
from test_rule_g02 import imported, decide


@pytest.mark.parametrize('archive',[False,True])
@pytest.mark.parametrize('fast',[False,True],ids=['ordinary','quick'])
def test_rework_requires_primary(tmp_path, archive, fast):
    db, admin, reviewer, original = imported(tmp_path,'only-collab',archive)
    with db:
        row = decide(TaskService(db,reviewer), original, 'reject', reason='补验收材料')
        key = row['id']
        uid, = row['collaborator_ids']
        worker = principal_for_user(db.get(User,uid))
        svc = TaskService(db,worker)
        def submit(current):
            if fast:
                return handle_own(db,worker,key,SubmitOwn(expected_version=current['version'],
                    request_id='submit-01',summary='已补件'))
            return decide(svc,current,'submit',summary='已补件')
        with pytest.raises(AppError) as err:
            submit(row)
        assert err.value.code == 'ASSIGNMENT_BLOCKED' and '主执行人' in err.value.message
        db.rollback()
        for item in (svc.get_task(key),next(t for t in svc.list_tasks() if t['id']==key)):
            assert item['assignment_blocked'] and not {'submit','submit_own'}.intersection(item['allowed_actions'])
            assert item['return_reason']=='补验收材料' and item['progress']==90
            assert not item['assignee_id'] and item['version']==row['version'] and item['collaborator_ids']==[uid]
        assert db.query(Delivery).filter_by(task_id=key).count()==int(archive)
        assert not db.scalar(select(TaskEvent.id).filter_by(task_id=key,action='claim'))
        changed = decide(TaskService(db,admin),row,'reassign',assignee_id=uid,collaborator_ids=[],reason='明确主办')
        with pytest.raises(AppError) as stale:
            submit(row)
        assert stale.value.code=='VERSION_CONFLICT'
        db.rollback()
        assert submit(changed)['status']=='pending_review'
        if fast:
            assert submit(changed)['status']=='pending_review'
        assert db.get(Task,key).assignee_id==uid
        assert db.query(Delivery).filter_by(task_id=key).count()==1+int(archive)
        assert db.query(TaskEvent).filter_by(task_id=key,action='submit').count()==1


@pytest.mark.parametrize('shape',['none','staffed'])
def test_other_return_routes(tmp_path,shape):
    db, _, reviewer, original = imported(tmp_path,shape,False)
    with db:
        row=decide(TaskService(db,reviewer), original,'reject',reason='补件')
        worker=principal_for_user(db.scalar(select(User).filter_by(username='开发乙')))
        assert row['status']==('todo' if shape=='none' else 'in_progress')
        assert not row.get('assignment_blocked')
        result=handle_own(db,worker,row['id'],SubmitOwn(expected_version=row['version'],request_id='x',summary='已补'))
        assert result['status']=='pending_review'
        assert result['assignee_id']==(row['assignee_id'] or worker.id)
