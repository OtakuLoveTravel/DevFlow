"""普通前置仅在指定的项目和依赖对上允许送验接续。"""
import json

import pytest
from sqlalchemy import select

from task_center.agent_runner.runner import Runner
from task_center.core.errors import AppError
from task_center.models import Delivery, Project, Task, TaskDependency, TaskReview, UserWorkspace
from task_center.services import TaskService
from test_agent_runner import setup_runner, run, commit
from test_devices import call, client
from test_mcp import mcp_db, published_task
from test_subscription_autonomy import Platform


@pytest.fixture
def gate(tmp_path, monkeypatch):
    def enable(child, parent, project='p1'):
        path = tmp_path / (project + '.json')
        path.write_text(json.dumps(dict(project_id=project, edges={child['id']: [parent['id']]})))
        monkeypatch.setenv('TASK_CENTER_SUBMISSION_GATE_FILE', str(path))
    return enable


def deliver(service, task):
    started = service.action(task['id'], 'start', dict(expected_version=task['version']))
    return service.action(task['id'], 'submit', dict(expected_version=started['version'], summary='交付验收'))


def test_subscription_releases_once_without_accepting(mcp_db, setup_runner, gate):
    local, _, repo, _ = setup_runner
    local.config.update(worker_handoff=True, user_id='alice', max_parallel_tasks=1)
    runner = Runner(local.config, Platform(mcp_db['token']))
    commit(repo, '基线')
    parent, child, other = [published_task(mcp_db, title=t) for t in ('前置', '本批', '同项其他')]
    gate(child, parent)
    with mcp_db['factory']() as db:
        db.get(Project, 'p1').git_url = 'https://git.example/repo.git'
        db.add(UserWorkspace(user_id='alice', project_id='p1', local_directory=str(repo)))
        for row in (child, other):
            db.add(TaskDependency(task_id=row['id'], depends_on_id=parent['id']))
        db.commit()
        service = TaskService(db, mcp_db['alice'])
        started = service.action(parent['id'], 'start', dict(expected_version=parent['version']))
        held = service.action(parent['id'], 'progress', dict(expected_version=started['version'], blocked_reason='等待资料'))
    device = run(runner.device_heartbeat())
    plugin = client(mcp_db, dispatcher=True)
    for row in (other, child):
        call(plugin, 'request_run', task_id=row['id'], expected_version=row['version'], device_id=device['id'])
    assert not run(runner.scan())['dispatches']
    with mcp_db['factory']() as db:
        service = TaskService(db, mcp_db['alice'])
        service.action(parent['id'], 'submit', dict(expected_version=held['version'], summary='交付验收'))
        assert not service.get_task(child['id'])['dependency_blocked']
        assert service.get_task(other['id'])['dependency_blocked']
    assert [d['task_id'] for d in run(runner.scan())['dispatches']] == [child['id']]
    assert not run(runner.scan())['dispatches']
    with mcp_db['factory']() as db:
        assert db.get(Task, parent['id']).status == 'pending_review'
        assert not db.scalar(select(TaskReview.id))


def test_return_reblocks_until_resubmission_and_manual_acceptance(mcp_db, gate):
    parent, child = [published_task(mcp_db, title=t) for t in ('前置', '后续')]
    gate(child, parent)
    with mcp_db['factory']() as db:
        db.add(TaskDependency(task_id=child['id'], depends_on_id=parent['id']))
        db.commit()
        service = TaskService(db, mcp_db['alice'])
        reviewer = TaskService(db, mcp_db['admin'])
        submitted = deliver(service, parent)
        started = service.action(child['id'], 'start', dict(expected_version=child['version']))
        delivery = db.scalar(select(Delivery).where(Delivery.task_id == parent['id']))
        returned = reviewer.action(parent['id'], 'reject', dict(expected_version=submitted['version'],
                                   delivery_id=delivery.id, reason='需修订'))
        assert service.get_task(child['id'])['dependency_blocked']
        with pytest.raises(AppError) as exc:
            service.action(child['id'], 'submit', dict(expected_version=started['version'], summary='等待修订'))
        assert exc.value.code == 'DEPENDENCY_BLOCKED'
        revised = service.action(parent['id'], 'submit', dict(expected_version=returned['version'], summary='已修订'))
        assert not service.get_task(child['id'])['dependency_blocked']
        latest = db.scalar(select(Delivery).where(Delivery.task_id == parent['id']).order_by(Delivery.version.desc()))
        reviewer.action(parent['id'], 'accept', dict(expected_version=revised['version'], delivery_id=latest.id))
        assert not service.get_task(child['id'])['dependency_blocked']


def test_project_edge_latest_delivery_and_strict_round(mcp_db, gate, tmp_path, monkeypatch):
    parent, child, extra = [published_task(mcp_db, title=t) for t in ('前置', '后续', '新增前置')]
    with mcp_db['factory']() as db:
        relation = TaskDependency(task_id=child['id'], depends_on_id=parent['id'])
        db.add(relation)
        db.commit()
        service = TaskService(db, mcp_db['alice'])
        def blocked():
            return service.get_task(child['id'])['dependency_blocked']
        deliver(service, parent)
        assert blocked()
        invalid = tmp_path / 'invalid.json'
        invalid.write_text('{')
        monkeypatch.setenv('TASK_CENTER_SUBMISSION_GATE_FILE', str(invalid))
        assert blocked()
        gate(child, parent, 'p2')
        assert blocked()
        gate(child, parent)
        assert not blocked()
        if hasattr(relation, 'source_round'):
            relation.source_round = ''
            db.commit()
            assert blocked()
            relation.source_round = None
            db.commit()
        delivery = db.scalar(select(Delivery).where(Delivery.task_id == parent['id']))
        from task_center.models import ARCHIVED_DELIVERY
        delivery.summary = ARCHIVED_DELIVERY
        db.commit()
        # 同文的结构化直接交付仍可接续。旧归档没有提交归属，不能放行。
        assert delivery.attribution == {'mode':'direct'} and not blocked()
        delivery.attribution = None
        db.commit()
        assert blocked()
        delivery.summary = '核验'
        db.commit()
        assert not blocked()
        db.add(TaskDependency(task_id=child['id'], depends_on_id=extra['id']))
        db.commit()
        deliver(service, extra)
        assert blocked()
