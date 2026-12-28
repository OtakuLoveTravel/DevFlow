"""两个独立 SQLite 会话同时办理同一事项，验证重复点击与竞争认领。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.models import Delivery, Task, TaskLink, User
from task_center.personal_work import AddTodo, RecordCompleted, SubmitOwn, add_todo, handle_own, record_completed
from task_center.services import TaskService
from task_center.task_testing import dispatch
from test_api import api_ctx
from test_personal_work import todo
from test_test_dispatch import finished


def concurrent_requests(factory, perform, names=('alice', 'alice')):
    ready = Barrier(2, timeout=5)

    def request(info):
        index, name = info
        with factory() as db:
            actor = principal_for_user(db.get(User, name))
            ready.wait()
            try:
                return 'done', perform(db, actor, index)
            except AppError as error:
                db.rollback()
                return 'error', error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(request, enumerate(names)))


@pytest.mark.parametrize('same_id', [False, True])
@pytest.mark.parametrize('completed', [False, True])
def test_simultaneous_personal_records_use_one_task(api_ctx, same_id, completed):
    _, _, factory, _ = api_ctx

    def save(db, actor, index):
        request, operation = (RecordCompleted, record_completed) if completed else (AddTodo, add_todo)
        data = request(request_id='same' if same_id else str(index),
                       project_id='project', title='核对周报')
        return operation(db, actor, data)['id']

    rows = concurrent_requests(factory, save)
    with factory() as db:
        task = db.query(Task).one()
        assert task.recorded_by_self is completed
        assert task.status == ('accepted' if completed else 'todo')
        if same_id:
            assert rows == [('done', task.id)] * 2
        else:
            assert sorted(rows) == [('done', task.id), ('error', 'EXISTING_WORK')]


@pytest.mark.parametrize('two_people', [False, True])
def test_simultaneous_claim_and_submit_use_one_delivery(api_ctx, two_people):
    client, login, factory, _ = api_ctx
    source = todo(client, login)

    def submit(db, actor, index):
        data = SubmitOwn(request_id='send', expected_version=source['version'], summary='交付核对')
        return handle_own(db, actor, source['id'], data)['id']

    rows = concurrent_requests(factory, submit, ('alice', 'bob') if two_people else ('alice', 'alice'))
    with factory() as db:
        assert db.query(Delivery).count() == 1
        task = db.get(Task, source['id'])
        assert task.status == 'pending_review'
        if two_people:
            other = 'bob' if task.assignee_id == 'alice' else 'alice'
            service = TaskService(db, principal_for_user(db.get(User, other)))
            # 其他成员接手后已不具备阅读权限，不能回传版本与新执行人信息。
            assert not service.can_access(task)
            assert sorted(rows) == [('done', task.id), ('error', 'NOT_FOUND')]
        else:
            assert rows == [('done', task.id)] * 2


@pytest.mark.parametrize('same_stage', [False, True])
def test_simultaneous_stage_choices_keep_one_current_path(api_ctx, same_stage):
    client, login, factory, _ = api_ctx
    source, _ = finished(client, login, 'requirement')

    def send(db, actor, index):
        stage = 'development' if index == 0 or same_stage else 'test'
        data = dispatch(db, actor, source['id'], {'expected_version': source['version']}, stage=stage)
        return data['ticket']['id']

    rows = concurrent_requests(factory, send, ('alice', 'admin'))
    with factory() as db:
        child = db.query(TaskLink).one().task_id
        if same_stage:
            assert rows == [('done', child)] * 2
        else:
            assert sorted(rows) == [('done', child), ('error', 'INVALID_TRANSITION')]
