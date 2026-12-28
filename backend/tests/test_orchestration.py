from uuid import uuid4

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.devices import timestamp
from task_center.execution_records import FlowNode, FlowRun, Operation
from task_center.feature05 import Command, operate
from task_center.flow_templates import save_flow, SaveFlow
from task_center.models import Task
from task_center.orchestration import ordered, summary, list_available_agents
from test_devices import register
from test_mcp import mcp_db, published_task


def invoke(ctx, task, actor='admin', **kwargs):
    with ctx['factory']() as db:
        return operate(task['id'], Command(**kwargs, expected_version=task['version']), db, ctx[actor])


def act(ctx, task, actor='admin', **kwargs):
    kwargs.setdefault('request_id', str(uuid4()))
    preview = invoke(ctx, task, actor, **kwargs)
    return invoke(ctx, task, actor, **kwargs, confirmation=preview['confirmation'])


def template(ctx, policy=None, **options):
    nodes = [dict(id=k, title=k, role=k, mode='hybrid', owner_id='alice', output='成果', workspace=k)
             for k in ['frontend', 'backend', 'test']]
    for node in nodes:
        node.update((policy or {}).get(node['id'], {}))
    nodes[2]['after'] = ['frontend', 'backend']
    nodes.append(dict(id='review', title='人审', role='主管', review=True, owner_id='admin',
                      after=['test'], output='结论'))
    with ctx['factory']() as db:
        result = save_flow(db, ctx['admin'], SaveFlow(name='合成流程', nodes=nodes, project_id='p1',
                           request_id=str(uuid4()), **options))
        db.commit()
        return result['id']


def test_cycle_and_unknown_edge():
    with pytest.raises(AppError):
        ordered([dict(id='a', after=['b']), dict(id='b', after=['a'])])
    with pytest.raises(AppError):
        ordered([dict(id='a', after=['missing'])])


def test_parallel_join_and_pinned_version(mcp_db):
    root = published_task(mcp_db)
    version = template(mcp_db)
    args = dict(action='instantiate', target=version, request_id='unique')
    with pytest.raises(AppError):
        invoke(mcp_db, root, 'alice', **args)
    result = act(mcp_db, root, **args)
    assert len(result['published']) == 2
    assert invoke(mcp_db, root, **args) == result
    template(mcp_db, previous=version, enabled=False)
    with mcp_db['factory']() as db:
        run = db.get(FlowRun, root['id'])
        ids = run.children
        assert ids['review'] == root['id']
        assert db.get(Task, ids['test']).status == 'draft'
        assert run.snapshot['template_version'] == version
        db.get(Task, ids['frontend']).status = 'accepted'
        db.get(Task, ids['backend']).status = 'paused'
        db.commit()
    assert not act(mcp_db, root, action='advance')['published']
    with mcp_db['factory']() as db:
        db.get(Task, ids['backend']).status = 'accepted'
        db.commit()
    assert act(mcp_db, root, action='advance')['published'] == [ids['test']]
    with mcp_db['factory']() as db:
        assert not summary(db, mcp_db['admin'], db.get(Task, root['id']))['accepted']


def test_expired_confirmation_and_actor_isolation(mcp_db):
    root = published_task(mcp_db)
    args = dict(action='pause', reason='核对前置', request_id='pause')
    ticket = invoke(mcp_db, root, **args)
    with pytest.raises(AppError):
        invoke(mcp_db, root, 'alice', confirmation=ticket['confirmation'], **args)
    with mcp_db['factory']() as db:
        db.get(Operation, ticket['confirmation']).created_at = timestamp(-601)
        db.commit()
    with pytest.raises(AppError):
        invoke(mcp_db, root, confirmation=ticket['confirmation'], **args)
    assert act(mcp_db, root, action='pause', reason='前置未完成')['state'] == 'paused'


def test_device_reservation_excludes_second_dispatch(mcp_db):
    root = published_task(mcp_db)
    device = register(mcp_db['token'])
    with mcp_db['factory']() as db:
        assert list_available_agents(db, mcp_db['alice'], 'p1', ['execute'])
        assert not list_available_agents(db, mcp_db['alice'], 'p1', ['unknown'])
        with pytest.raises(AppError):
            list_available_agents(db, mcp_db['alice'], 'p2', [])
    result = act(mcp_db, root, 'alice', action='dispatch', target=device['id'])
    with mcp_db['factory']() as db:
        conflicts = []
        assert not list_available_agents(db, mcp_db['alice'], 'p1', [], conflicts=conflicts)
        assert conflicts[0]['reason'] == 'device_busy'
    assert act(mcp_db, root, 'alice', action='cancel_run', target=result['reservation'])['state'] == 'cancelled'


@pytest.mark.parametrize('same_workspace',[False,True])
def test_queued_flow_nodes_do_not_reserve_each_others_execution_slot(mcp_db,same_workspace):
    from task_center.services import TaskService
    from test_devices import KEY, call, client
    root = published_task(mcp_db)
    flow_template = template(mcp_db)
    act(mcp_db, root, action='instantiate', target=flow_template)
    if same_workspace:
        other = published_task(mcp_db, title='另一个独立需求')
        act(mcp_db, other, action='instantiate', target=flow_template)
    token = mcp_db['token']
    device = register(token)
    plugin = client(mcp_db, dispatcher=True)
    queue = []
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        second = db.get(FlowRun,other['id']).children['frontend'] if same_workspace else ids['backend']
        for task_id in (ids['frontend'],second):
            row = db.get(Task,task_id)
            task = TaskService(db, mcp_db['alice']).action(row.id, 'set_ai_execution', dict(
                expected_version=row.version, ai_execution_confirmed=True, ai_instructions='按标准验证'))
            request = call(plugin,'request_run',task_id=row.id,expected_version=task['version'],device_id=device['id'])
            queue.append(dict(task_id=row.id,expected_version=task['version'],device_key=KEY,run_request_id=request['id']))
    first = call(token,'claim_task',**queue[0])
    with pytest.raises(AppError) as err:
        call(token,'claim_task',**queue[1])
    assert err.value.code in ('DEVICE_BUSY','CONCURRENCY_LIMIT','WORKSPACE_BUSY')
    blocked = call(token,'update_progress',task_id=ids['frontend'],lease_id=first['lease_id'],
                   expected_version=first['version'],progress=10,blocked_reason='等样表')
    call(token,'release_claim',task_id=ids['frontend'],lease_id=first['lease_id'],lease_version=first['lease_version'])
    assert call(token,'claim_task',**queue[1])['status']=='in_progress'
    with mcp_db['factory']() as db:
        assert db.get(Task, ids['test']).status=='draft'
        with pytest.raises(AppError) as conflict:
            TaskService(db,mcp_db['alice']).action(ids['frontend'],'progress',
                dict(expected_version=blocked['version'],blocked_reason=''))
        assert conflict.value.code==('WORKSPACE_BUSY' if same_workspace else 'CONCURRENCY_LIMIT')


def test_rework_keeps_frontend_and_requires_fresh_regression(mcp_db):
    from task_center.services import TaskService

    root = published_task(mcp_db)
    act(mcp_db, root, action='instantiate', target=template(mcp_db))
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        def perform(key, action):
            task = db.get(Task, ids[key])
            actor = mcp_db['admin' if action == 'accept' else 'alice']
            return TaskService(db, actor).action(task.id, action, {
                'expected_version':task.version, 'summary':'提交可核验成果', 'test_evidence':'合成测试通过'})

        with pytest.raises(AppError):
            perform('review', 'start')
        db.rollback()
        for key in ('frontend', 'backend'):
            for action in ('start', 'submit', 'accept'):
                perform(key, action)
        act(mcp_db, root, action='advance')
        db.expire_all()
        for action in ('start', 'submit', 'accept'):
            perform('test', action)
        for key in ('backend', 'test'):
            task = db.get(Task, ids[key])
            act(mcp_db, dict(id=task.id, version=task.version), action='return_accepted', reason='接口变更')
            db.expire_all()
            assert db.get(Task, ids['frontend']).status == 'accepted'
            for action in ('submit', 'accept'):
                perform(key, action)
            if key == 'backend':
                nodes = {n['node_id']:n for n in summary(db, mcp_db['admin'], db.get(Task, root['id']))['nodes']}
                assert nodes['test']['needs_review'] and nodes['test']['ready']
                assert nodes['review']['missing'] == ['test']
                assert nodes['frontend']['valid']
                from task_center.team_flow import build_team_flow
                office=build_team_flow(db,mcp_db['admin'],'p1')
                affected={n['id'] for n in office['nodes'] if n['needs_review']}
                assert affected=={ids['test']} and affected.issubset(office['decisions'])
                assert 'test' not in [n['title'] for n in office['nodes'] if n['status']=='in_progress']
                with pytest.raises(AppError):
                    perform('review', 'start')
                db.rollback()
        for action in ('start', 'submit', 'accept'):
            perform('review', action)
        flow = summary(db, mcp_db['admin'], db.get(Task, root['id']))
        assert flow['accepted'] and [n['delivery_version'] for n in flow['nodes']] == [1, 2, 2, 1]


def test_workspace_conflict_and_unauthorized_child(mcp_db):
    from task_center.orchestration import guard_flow
    from task_center.entrypoints.mcp.models import AgentCredential
    root = published_task(mcp_db)
    act(mcp_db, root, action='instantiate', target=template(mcp_db))
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        db.get(FlowNode, ids['backend']).workspace = 'frontend'
        db.get(Task, ids['backend']).status = 'in_progress'
        db.flush()
        with pytest.raises(AppError) as error:
            guard_flow(db, db.get(Task, ids['frontend']), db.get(AgentCredential, mcp_db['credential_id']))
        assert error.value.code == 'WORKSPACE_BUSY'
        db.get(Task, ids['backend']).project_id = 'p2'
        db.flush()
        with pytest.raises(AppError):
            summary(db, mcp_db['alice'], db.get(Task, root['id']))


def test_http_csrf_and_session(mcp_db):
    from hashlib import sha256
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from task_center.core.security import session_cookie
    from task_center.feature05 import router
    from task_center.models import WebSession

    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        db.add(WebSession(token_hash=sha256(b'synthetic').hexdigest(), user_id='alice',
                          csrf='test-csrf', expires_at=timestamp(100)))
        db.commit()
    app = FastAPI()
    app.include_router(router)
    @app.exception_handler(AppError)
    async def handle(_, exc):
        return JSONResponse(dict(code=exc.code), status_code=exc.status)
    with TestClient(app) as web:
        url = '/api/v1/execution/' + task['id']
        assert web.get(url).status_code == 401
        web.cookies.set(session_cookie(), 'synthetic')
        assert web.get(url).json()['own']
        assert web.get('/api/v1/execution').json()['items'][0]['id'] == task['id']
        payload = dict(action='remind', request_id='http', expected_version=task['version'], reason='人工检查')
        assert web.post(url, json=payload).status_code == 403
        web.headers['x-csrf-token'] = 'test-csrf'
        payload['confirmation'] = web.post(url, json=payload).json()['confirmation']
        assert web.post(url, json=payload).json()['state'] == 'requested'
        assert web.get(url).json()['status']['requests'][0]['action'] == 'remind'


def test_0035_roundtrip():
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from task_center.core.database import Base

    path = Path(__file__).resolve().parents[1] / 'migrations/versions/0035_feature05.py'
    spec = spec_from_file_location('feature05_migration', path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = sa.create_engine('sqlite://')
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE tasks (id VARCHAR PRIMARY KEY)')
        module.op = Operations(MigrationContext.configure(conn))
        module.upgrade()
        tables = {k for k in Base.metadata.tables if k.startswith('execution_')}
        assert set(sa.inspect(conn).get_table_names()) == tables | {'tasks'}
        for name in tables:
            assert {c['name'] for c in sa.inspect(conn).get_columns(name)} == set(Base.metadata.tables[name].columns.keys())
        module.downgrade()
        assert sa.inspect(conn).get_table_names() == ['tasks']


def test_deadline_and_retry_budget(mcp_db):
    from task_center.models import TaskEvent
    from task_center.orchestration import execution_policy
    from task_center.services import TaskService
    root = published_task(mcp_db)
    version = template(mcp_db, {'backend':dict(on_failure='retry',retry_limit=1,timeout_minutes=1)})
    act(mcp_db, root, action='instantiate', target=version)
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        worker = TaskService(db, mcp_db['alice'])
        row = db.get(Task, ids['backend'])
        task = worker.action(row.id, 'start', {'expected_version':row.version})
        other = db.get(Task, ids['frontend'])
        with pytest.raises(AppError) as conflict:
            worker.action(other.id, 'start', {'expected_version':other.version})
        assert conflict.value.code == 'CONCURRENCY_LIMIT'
        db.scalar(select(TaskEvent).filter_by(task_id=row.id, action='start')).created_at = timestamp(-65)
        db.commit()
        assert execution_policy(db, row)['fault'] == 'timeout'
        with pytest.raises(AppError):
            worker.action(row.id, 'submit', dict(expected_version=row.version, summary='迟到'))
    with pytest.raises(AppError):
        act(mcp_db, task, action='flow_retry', reason='无回执')
    act(mcp_db, task, action='verify_stop', reason='已核验停止', stopped_clean_pushed=True)
    act(mcp_db, task, action='flow_retry', reason='已核对')
    with mcp_db['factory']() as db:
        row = db.get(Task, task['id'])
        policy = execution_policy(db, row)
        assert policy['retries'] == 1 and not policy['fault']
        db.scalar(select(TaskEvent).filter_by(task_id=row.id, action='execution_stopped')).created_at = timestamp(-62)
        db.scalar(select(TaskEvent).filter_by(task_id=row.id, action='flow_retry')).created_at = timestamp(-61)
        db.commit()
        assert execution_policy(db, row)['route'] == 'manual'
    act(mcp_db, task, action='verify_stop', reason='已核实', stopped_clean_pushed=True)
    with pytest.raises(AppError):
        act(mcp_db, task, action='flow_retry', reason='超限')
    act(mcp_db, task, action='flow_reset', reason='人工处理')


def test_failure_returns_only_selected_input(mcp_db):
    from task_center.models import TaskEvent
    from task_center.services import TaskService
    root = published_task(mcp_db)
    version = template(mcp_db, {'test':dict(on_failure='return')})
    act(mcp_db, root, action='instantiate', target=version)
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        worker = TaskService(db, mcp_db['alice'])
        for key in ('frontend','backend'):
            row = db.get(Task, ids[key])
            worker.action(row.id, 'start', dict(expected_version=row.version))
            worker.action(row.id, 'submit', dict(expected_version=row.version, summary='成果'))
            TaskService(db, mcp_db['admin']).action(row.id, 'accept', dict(expected_version=row.version))
        act(mcp_db, root, action='advance')
        db.expire_all()
        test = db.get(Task, ids['test'])
        task = worker.action(test.id, 'start', dict(expected_version=test.version))
        db.add(TaskEvent(action='execution_failed', actor_id='alice', task_id=test.id, details={}))
        db.commit()
    act(mcp_db, task, action='verify_stop', stopped_clean_pushed=True, reason='已核验停止')
    with pytest.raises(AppError):
        act(mcp_db, task, action='flow_return', target=root['id'], reason='错误目标')
    act(mcp_db, task, action='flow_return', target=ids['backend'], reason='接口有误')
    with mcp_db['factory']() as db:
        assert [db.get(Task, ids[k]).status for k in ('frontend','backend','test')] == [
            'accepted', 'in_progress', 'paused']


def test_suggestion_is_saved_before_explicit_dispatch(mcp_db):
    root = published_task(mcp_db)
    plan = act(mcp_db, root, action='suggest_flow', target='en-US')
    with mcp_db['factory']() as db:
        assert not db.get(FlowRun, root['id'])
        assert len(list(db.scalars(select(Task)))) == 1
    result = act(mcp_db, root, action='instantiate', target=plan['id'])
    with mcp_db['factory']() as db:
        children = db.get(FlowRun, root['id']).children
        assert set(children) == {'analysis','frontend','backend','test','docs','data','review'}
        assert result['published'] == [children['analysis']]


def test_any_join_waits_until_unselected_branch_is_closed(mcp_db):
    root = published_task(mcp_db)
    version = template(mcp_db, {'test':dict(join='any', unselected='manual')})
    act(mcp_db, root, action='instantiate', target=version)
    with mcp_db['factory']() as db:
        ids = db.get(FlowRun, root['id']).children
        db.get(Task, ids['frontend']).status = 'accepted'
        db.commit()
    assert not act(mcp_db, root, action='advance')['published']
    with mcp_db['factory']() as db:
        other = db.get(Task, ids['backend'])
        act(mcp_db, dict(id=other.id, version=other.version), action='cancel', reason='选择并行方案一')
    assert act(mcp_db, root, action='advance')['published'] == [ids['test']]
    with mcp_db['factory']() as db:
        for key in ('test', 'review'):
            db.get(Task, ids[key]).status = 'accepted'
        db.flush()
        flow = summary(db, mcp_db['admin'], db.get(Task, root['id']))
        assert flow['accepted']
        test = next(n for n in flow['nodes'] if n['node_id'] == 'test')
        assert test['received'] == ['frontend'] and not test['missing']


def test_office_role_names_require_visible_parent(mcp_db):
    from task_center.team_flow import build_team_flow
    root = published_task(mcp_db)
    version = template(mcp_db, {'frontend': {'display_name': '小前', 'concurrency': 2}})
    act(mcp_db, root, action='instantiate', target=version)
    with mcp_db['factory']() as db:
        child = db.get(FlowRun, root['id']).children['frontend']
        snapshot = build_team_flow(db, mcp_db['admin'], 'p1')
        job = next(n['job'] for n in snapshot['nodes'] if n['id'] == child)
        assert job['name'] == '小前' and job['concurrency'] == 2 and job['root_id'] == root['id']
        restricted = build_team_flow(db, mcp_db['admin'], 'p1', task_id=child)
        assert restricted['nodes'][0]['job'] is None


def test_suggestion_reason_preserves_human_review_and_load(mcp_db):
    root=published_task(mcp_db)
    plan=invoke(mcp_db,root,action='suggest_flow',request_id=str(uuid4()),target='zh-CN')
    affected=plan['impact']['affected']
    assert affected[-1]['recommendation']['basis']=='reviewer'
    assert affected[0]['recommendation']['basis'] in ('load','skill')
    assert affected[1]['recommendation']['assigned']>affected[0]['recommendation']['assigned']
