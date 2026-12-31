"""G05 助手发布的回执须有真实发布来源。"""
import pytest
from sqlalchemy import func, select

from task_center.integrations.records import Notification
from task_center.models import Task, TaskEvent
from test_api import api_ctx
from test_personal_work import completed
from test_rule_r03 import change_project
from test_rule_r04 import downgrade
from test_ticket_workflow import TASKS, action, draft


def attempt(c, *rows):
    ids = [r['id'] for r in rows]
    response = c.post('/api/v1/drafts/publish',json=dict(task_ids=ids,versions={r['id']:r['version'] for r in rows}))
    assert response.status_code == 200, response.text
    result = response.json()
    assert [item['task_id'] for item in result] == ids
    return result


def written(factory,task):
    with factory() as db:
        return (db.scalar(select(func.count()).select_from(TaskEvent).filter_by(task_id=task['id'],action='publish')),
                db.scalar(select(func.count()).select_from(Notification).filter_by(task_id=task['id'])))


def test_recycle_restore_and_duplicate_click(api_ctx):
    c,login,factory,_ = api_ctx
    login('admin')
    task = draft(c).json()
    discarded = action(c,task,'discard_draft')
    failed, = attempt(c,task)
    assert failed['code'] == 'TASK_RECYCLED' and not failed['ok'] and '恢复' in failed['message']
    assert 'task' not in failed and written(factory,task) == (0,0)
    restored = action(c,discarded,'restore_draft')
    assert attempt(c,task)[0]['code'] == 'VERSION_CONFLICT'
    first, duplicate = attempt(c,restored,restored)
    assert first['ok'] and not first.get('already_published') and duplicate['already_published']
    assert attempt(c,restored)[0]['already_published'] and written(factory,task) == (1,1)


@pytest.mark.parametrize('cancelled',[True,False])
def test_real_publication_replays_without_new_event(api_ctx,cancelled):
    c,login,factory,_ = api_ctx
    login('admin')
    task = draft(c).json()
    sent = action(c,task,'publish')
    if cancelled:
        sent = action(c,sent,'cancel',reason='需求取消')
    saved, = attempt(c,task)
    assert saved['already_published'] and saved['task']['status'] == sent['status']
    assert written(factory,task) == (1,1)


def test_legacy_initial_plan_without_publish_event_and_unpublished_cancellation(api_ctx):
    c,login,factory,_ = api_ctx
    login('admin')
    row = draft(c).json()
    action(c,row,'publish')
    stopped = action(c,draft(c).json(),'cancel',reason='不再需要')
    with factory() as db:
        db.delete(db.scalar(select(TaskEvent).filter_by(task_id=row['id'],action='publish')))
        db.commit()
    old, never = attempt(c,row,stopped)
    assert old['ok'] and old['already_published']
    assert not never['ok'] and never['code'] == 'PUBLISH_NOT_APPLICABLE'
    assert written(factory,row) == (0,1) and written(factory,stopped) == (0,0)


@pytest.mark.parametrize('block',['PROJECT_PAUSED','ASSIGNMENT_BLOCKED',None])
def test_mixed_block_keeps_original_line_classification(api_ctx,block):
    c,login,factory,_ = api_ctx
    login('admin')
    discarded = action(c,draft(c).json(),'discard_draft')
    record = c.post(TASKS+'/record-completed',json=completed()).json()
    sent = action(c,draft(c).json(),'publish')
    fresh = draft(c).json()
    if block=='PROJECT_PAUSED':
        change_project(c,'paused')
    if block=='ASSIGNMENT_BLOCKED':
        downgrade(c)
    rows = [sent,discarded,record,dict(id='unknown',version=1),dict(fresh,version=0),discarded]
    for _ in range(2):
        result = attempt(c,*rows)
        assert sum(r['ok'] for r in result) == 1
        assert result[0]['already_published']
        assert [r['code'] for r in result[1:]] == ['TASK_RECYCLED','PUBLISH_NOT_APPLICABLE',
            'NOT_FOUND',block or 'VERSION_CONFLICT','TASK_RECYCLED']
        assert all('task' not in r and 'already_published' not in r for r in result[1:])
    with factory() as db:
        assert db.get(Task,fresh['id']).status == 'draft'
    assert written(factory,fresh) == (0,0) and written(factory,discarded) == (0,0)


def test_hidden_recycle_and_missing_are_indistinguishable(api_ctx):
    c,login,factory,_ = api_ctx
    login('admin')
    discarded = action(c,draft(c,assignee_id='bob').json(),'discard_draft')
    login('bob')
    hidden, absent = attempt(c,discarded,dict(id='unknown',version=1))
    assert hidden['code'] == absent['code'] == 'NOT_FOUND'
    assert hidden['message'] == absent['message'] and 'task' not in hidden
