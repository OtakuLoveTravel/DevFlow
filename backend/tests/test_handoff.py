from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.devices import Device, timestamp
from task_center.entrypoints.mcp.models import AgentCredential, TaskLease
from task_center.entrypoints.mcp.service import dispatch
from task_center.execution_records import StepEvent
from task_center.execution_status import public_session_status
from task_center.models import Task
from test_agent_runner import setup_runner, run
from test_devices import call, client, register
from test_mcp import mcp_db, published_task


@pytest.fixture
def active(mcp_db):
    task = published_task(mcp_db)
    token = mcp_db['token']
    claim = call(token, 'claim_task', task_id=task['id'], expected_version=task['version'])
    status = read_tool(token, 'get_execution_status', task_id=task['id'])
    return dict(task_id=task['id'], expected_version=status['version'], lease_id=claim['lease_id'])


def evidence():
    return dict(goal='开发', done='已编译', remaining='测试', branch='main', commit='a'*40,
                files='main.py', tests='未验证', risks='待回归', materials='任务附件', next='跑测试')


def stop_args(token, active):
    row = call(token, 'save_handoff', **active, evidence=evidence())
    return dict(**active, handoff_id=row['handoff_id'], stopped=True, pushed=True, clean=True, commit='a'*40)


@pytest.mark.parametrize('key', ['stopped', 'clean', 'pushed', 'commit', 'expected_version'])
def test_freeze_blocks_unsafe_release(mcp_db, active, key):
    token = mcp_db['token']
    args = stop_args(token, active)
    args[key] = {'commit':'b'*40, 'expected_version':999}.get(key, False)
    with pytest.raises(AppError):
        call(token, 'confirm_handoff_stop', **args)
    with pytest.raises(AppError, match='执行条件'):
        call(token, 'renew_claim', task_id=active['task_id'], lease_id=active['lease_id'], lease_version=1)
    assert read_tool(token, 'get_handoff', task_id=active['task_id'])['blockers'] == ['stop_and_sync_required']


def test_offline_and_revoked(mcp_db, active):
    token = mcp_db['token']
    register(token)
    args = stop_args(token, active)
    with mcp_db['factory']() as db:
        db.scalar(select(Device)).last_seen_at = timestamp(-200)
        db.commit()
    with pytest.raises(AppError) as error:
        call(token, 'confirm_handoff_stop', **args)
    assert error.value.code == 'DEVICE_OFFLINE'
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).active = False
        db.commit()
    with pytest.raises(AppError):
        read_tool(token, 'get_handoff', task_id=active['task_id'])


def test_atomic_transfer_and_old_writer_denied(mcp_db, active):
    token = mcp_db['token']
    args = stop_args(token, active)
    call(token, 'confirm_handoff_stop', **args)
    with pytest.raises(AppError):
        call(token, 'claim_task', task_id=active['task_id'], expected_version=active['expected_version'])
    accept = {k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')}
    with pytest.raises(AppError):
        call(token, 'receive_handoff', **accept, workspace_project_id='p2')

    def receive(key):
        try:
            return call(key, 'receive_handoff', **accept, workspace_project_id='p1')['lease_id']
        except AppError:
            return None
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(receive, [client(mcp_db), client(mcp_db)]))
    assert sum(bool(value) for value in results) == 1 and active['lease_id'] not in results
    from fastapi import Response
    from task_center.feature05 import details
    with mcp_db['factory']() as db:
        page = details(active['task_id'],Response(),db,mcp_db['admin'])
        assert page['handoff'] is None
        assert [(r['action'], r['by']) for r in page['progress']['transfers']] == [
            ('save_handoff','alice'), ('receive_handoff','alice')]
        assert 'commit' not in str(page['progress'])

    with pytest.raises(AppError):
        call(token, 'renew_claim', task_id=active['task_id'], lease_id=active['lease_id'], lease_version=1)


def test_session_binding_replay_timeout_and_reconnect(mcp_db, active):
    token = mcp_db['token']
    ident = active['task_id']
    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    args = dict(**active, **binding, kind='running', step_id='test', summary='执行测试',
                occurred_at=datetime.now(UTC).isoformat(), request_id='step-1')
    for key, value in [('attempt_id','old'),('session_alias','another'),('run_id','foreign'),
                       ('occurred_at', timestamp(-100)),('summary','/Users/private')]:
        with pytest.raises(AppError):
            dispatch(token, 'report_step_event', {**args, key:value})
    result = dispatch(token, 'report_step_event', args)
    assert dispatch(token, 'report_step_event', args) == result
    with pytest.raises(AppError):
        dispatch(token, 'report_step_event', {**args, 'summary':'changed'})
    with mcp_db['factory']() as db:
        event = db.scalars(select(StepEvent)).one()
        assert public_session_status(db, [ident], mcp_db['admin'])[ident][0]['state'] == 'running'
        from fastapi import Response
        from task_center.feature05 import details
        page = details(ident,Response(),db,mcp_db['admin'])
        step = page['status']['sessions'][0]
        assert step['sequence']==1 and step['by']=='alice'
        assert active['lease_id'] not in str(page['progress'])
        event.occurred_at = timestamp(-91)
        db.commit()
        assert public_session_status(db, [ident], mcp_db['alice'])[ident][0]['state'] == 'unknown'
    args.update(occurred_at=timestamp(), request_id='step-2')
    dispatch(token, 'report_step_event', args)
    status = read_tool(token, 'get_execution_status', task_id=ident)
    assert status['sessions'][0]['state'] == 'running' and active['lease_id'] not in str(status)
    with mcp_db['factory']() as db:
        assert db.get(TaskLease, active['lease_id']).version == 1
        assert db.get(Task, ident).version == active['expected_version']


def read_tool(token, name, **kwargs):
    return dispatch(token, name, kwargs)['data']


def test_runner_signal_requires_worker_and_observes_stop(setup_runner):
    from task_center.agent_runner.runner import RunnerError
    r, platform, repo, clock = setup_runner
    job = run(r.scan())['dispatches'][0]
    r.config['report_step_events'] = True
    signals = []
    requests = []
    default = platform.call

    async def capture(name, args):
        if name == 'get_execution_status':
            return dict(binding={'attempt_id':'a', 'run_id':'t1', 'session_alias':'session-a'},
                        requests=requests, allowed_actions=['confirm_execution_stop'] if requests else ['report_step_event'])
        if name == 'report_step_event':
            signals.append(args)
            return {}
        return await default(name, args)
    platform.call = capture
    for seconds in (0, 29, 1):
        clock[0] += seconds
        run(r.worker_check('t1', job['run_id'], repo, 'private-thread'))
    assert len(signals) == 2 and 'private-thread' not in str(signals)
    clock[0] += 30
    run(r.step_signal(r.state['jobs']['t1']))
    assert len(signals) == 2
    requests.append(dict(action='stop', attempt='a'))
    with pytest.raises(RunnerError):
        run(r.worker_check('t1', job['run_id'], repo, 'private-thread'))


@pytest.mark.parametrize('action, actor', [('recover', 'alice'), ('abort_handoff', 'admin')])
def test_ready_version_drift_manual_recheck_or_abort(mcp_db, active, action, actor):
    from task_center.feature05 import Command, operate
    from task_center.handoff import Handoff
    token = mcp_db['token']
    args = stop_args(token, active)
    call(token, 'confirm_handoff_stop', **args)
    ident = active['task_id']
    with mcp_db['factory']() as db:
        # 模拟升级前已经产生的陈旧 ready，绕过新版本的正常写保护仅用于构造历史夹具。
        task = db.get(Task, ident)
        task.version += 1
        db.commit()
        version = task.version
    receive = dict(task_id=ident, expected_version=version, handoff_id=args['handoff_id'],
                   workspace_project_id='p1', clean=True, commit='a'*40)
    with pytest.raises(AppError):
        call(token, 'receive_handoff', **receive)

    def confirm(checked):
        command = Command(action=action, expected_version=version, request_id=str(checked),
                          target=args['handoff_id'] if action == 'abort_handoff' else 'a'*40,
                          reason='已复核工作区和停机凭据', stopped_clean_pushed=checked)
        with mcp_db['factory']() as db:
            preview = operate(ident, command, db, mcp_db[actor])
        command.confirmation = preview['confirmation']
        with mcp_db['factory']() as db:
            return operate(ident, command, db, mcp_db[actor])

    with pytest.raises(AppError):
        confirm(False)
    result = confirm(True)
    assert result['previous']['version'] == version - 1
    with mcp_db['factory']() as db:
        assert db.get(Handoff, args['handoff_id']).evidence == evidence()
        assert not db.get(TaskLease, active['lease_id']).active
    if action == 'recover':
        assert call(token, 'receive_handoff', **receive)['lease_id'] != active['lease_id']
    else:
        with pytest.raises(AppError):
            call(token, 'receive_handoff', **receive)
        assert call(token, 'claim_task', task_id=ident, expected_version=version)['lease_id'] != active['lease_id']


def test_confirm_stopped_requires_bound_lease_and_explicit_evidence(mcp_db, active):
    from test_orchestration import act
    token = mcp_db['token']
    task = dict(id=active['task_id'], version=active['expected_version'])
    binding = read_tool(token, 'get_execution_status', task_id=task['id'])['binding']
    args = dict(**active, attempt_id=binding['attempt_id'], clean=True, pushed=True, stopped=True, commit='a'*40)
    with pytest.raises(AppError):
        call(token, 'confirm_execution_stop', **args)
    act(mcp_db, task, action='stop', reason='核查工作区')
    for key, value in [('attempt_id','stale'),('stopped',False),('clean',False),('pushed',False)]:
        with pytest.raises(AppError):
            call(token, 'confirm_execution_stop', **{**args, key:value})
    with pytest.raises(AppError):
        call(token, 'renew_claim', task_id=task['id'], lease_id=active['lease_id'], lease_version=1)
    assert call(token, 'confirm_execution_stop', **args)['state'] == 'stopped'
    with pytest.raises(AppError):
        call(token, 'claim_task', task_id=task['id'], expected_version=task['version'])
    act(mcp_db, task, action='flow_reset', reason='已核对工作区')
    assert call(token, 'claim_task', task_id=task['id'], expected_version=task['version'])['lease_id'] != active['lease_id']


def test_worker_receipt_is_never_inferred(setup_runner, monkeypatch):
    from task_center.agent_runner import runner
    r, platform, repo, clock = setup_runner
    run(r.scan())
    job = r.state['jobs']['t1']
    job.update(worker_protocol='local-files-v1', thread_id='private-thread')
    binding = {'attempt_id':'attempt'}
    replies = []
    async def capture(name, args):
        assert name == 'confirm_execution_stop'
        replies.append(args)
        return dict(state='stopped', attempt='attempt')
    platform.call = capture
    run(r.request_worker_stop(job, binding))
    assert not replies
    receipt = dict(run_id=job['run_id'],thread_id=job['thread_id'],commit='a'*40,
                   stopped=True,pushed=True,stop_challenge='old')
    r.handoff_json(job,'stopped.json',receipt)
    with pytest.raises(runner.RunnerError):
        run(r.request_worker_stop(job, binding))
    receipt.update(stop_challenge=job['stop_challenge'])
    r.handoff_json(job,'stopped.json',receipt)
    def git(_, *args):
        if args[0]=='status': return ''
        if args[0]=='branch': return 'main'
        if '--symbolic-full-name' in args: return 'refs/remotes/origin/main'
        return receipt['commit']
    monkeypatch.setattr(runner, 'git', git)
    run(r.request_worker_stop(job, binding))
    assert len(replies)==1 and job['state']=='stopped' and 'private-thread' not in str(replies)


@pytest.mark.parametrize('opt_in', [False, True])
def test_cli_stop_requires_local_authorization_and_never_implies_ack(setup_runner, opt_in):
    from task_center.agent_runner.cli_dispatch import tick
    r, platform, repo, clock = setup_runner
    run(r.scan())
    job = r.state['jobs']['t1']
    job.update(worker_protocol='local-files-v1', thread_id='private-thread', cli_pid=123, state='running')
    r.config.update(report_step_events=True, allow_controlled_stop=opt_in)
    class Child:
        pid = 123
        terminated = False
        def poll(self):
            return None
        def terminate(self):
            self.terminated = True
    child = Child()
    default = platform.call
    async def controlled(name, args):
        if name == 'get_execution_status':
            return dict(binding={'attempt_id':'x'}, allowed_actions=['confirm_execution_stop'])
        return await default(name, args)
    platform.call = controlled
    run(tick(r, {job['run_id']:child}, False))
    assert child.terminated is opt_in
    assert job.get('stop_challenge') and job['state'] != 'stopped'
    assert not any(name in {'confirm_execution_stop', 'release_claim'} for name, _ in platform.calls)


def test_bound_observer_cannot_fail_work_or_set_cost(mcp_db, active):
    token = mcp_db['token']
    status = read_tool(token, 'get_execution_status', task_id=active['task_id'])
    args = dict(**active, **status['binding'], step_id='test', kind='running',
                summary='回归中', occurred_at=timestamp())
    cost = dict(currency='CNY', amount_micros=1200000, source='provider_usage')
    call(token, 'report_step_event', **args, cost=cost)
    args.update(session_alias=status['observer_aliases'][0], kind='failed', summary='旁路检查失败')
    with pytest.raises(AppError):
        call(token, 'report_step_event', **args, cost=cost)
    call(token, 'report_step_event', **args)
    result = read_tool(token, 'get_execution_status', task_id=active['task_id'])
    assert result['cost'] == cost and len(result['sessions']) == 2
    assert result['policy']['route'] is None and result['state'] == 'leased'


def test_expired_reporting_client_requires_verified_stop_before_new_claim(mcp_db, active):
    from test_orchestration import act
    token = mcp_db['token']
    ident = active['task_id']
    task = dict(id=ident, version=active['expected_version'])
    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    call(token, 'report_step_event', **active, **binding, step_id='build', kind='running',
         summary='编译', occurred_at=timestamp())
    with mcp_db['factory']() as db:
        db.get(TaskLease, active['lease_id']).expires_at = timestamp(-1)
        db.commit()
    with pytest.raises(AppError):
        call(token, 'claim_task', task_id=ident, expected_version=task['version'])
    act(mcp_db, task, action='verify_stop', reason='核实停机', stopped_clean_pushed=True)
    with pytest.raises(AppError):
        call(token, 'claim_task', task_id=ident, expected_version=task['version'])
    act(mcp_db, task, action='flow_reset', reason='人工核实后恢复')
    assert call(token, 'claim_task', task_id=ident, expected_version=task['version'])['lease_id'] != active['lease_id']


def test_local_handoff_checker_never_confirms_dirty_or_unsynced(monkeypatch):
    import runpy
    from pathlib import Path
    script = Path(__file__).resolve().parents[2] / 'skills/devflow-handoff/scripts/check_workspace.py'
    check = runpy.run_path(str(script))['check']
    commit = 'b' * 40
    values = {('branch', '--show-current'):'main',
              ('status','--porcelain','--untracked-files=all','--ignore-submodules=none'):' M file',
              ('rev-parse','HEAD'):commit,
              ('rev-parse','--symbolic-full-name','@{upstream}'):'refs/remotes/origin/main',
              ('rev-parse','@{upstream}'):'a'*40}
    monkeypatch.setitem(check.__globals__, 'git', lambda *args:values[args])
    assert check('main', commit) == 'WORKSPACE_DIRTY'
    values[('status','--porcelain','--untracked-files=all','--ignore-submodules=none')] = ''
    assert check('main', commit) == 'NOT_SYNCED'
    values[('rev-parse','@{upstream}')] = commit
    assert check('main', commit) == 'LOCAL_CHECK_PASSED'
    assert check('other', commit) == 'BRANCH_MISMATCH'


def test_execution_attention_explains_pending_transfer(mcp_db, active):
    from fastapi import Response
    from task_center.feature05 import overview

    def task():
        with mcp_db['factory']() as db:
            rows = overview(Response(), db, mcp_db['admin'])['items']
            return next(row for row in rows if row['id'] == active['task_id'])

    assert task()['attention_reason'] is None
    stop_args(mcp_db['token'], active)
    row = task()
    assert row['exception'] and row['attention_reason'] == 'pending_handoff'
    assert 'main.py' not in str(row)


def test_office_waits_for_handoff_without_leaking_evidence(mcp_db, active):
    from task_center.team_flow import build_team_flow
    def desk():
        with mcp_db['factory']() as db:
            snap = build_team_flow(db, mcp_db['admin'], 'p1')
            assert 'main.py' not in str(snap)
            return next(d for d in snap['desks'] if d['id'] == 'alice')
    token = mcp_db['token']
    args = stop_args(token, active)
    assert desk()['waiting'][0]['transfer'] == 'frozen'
    call(token, 'confirm_handoff_stop', **args)
    assert desk()['current'] is None and desk()['waiting'][0]['transfer'] == 'ready'
    call(client(mcp_db), 'receive_handoff', workspace_project_id='p1',
         **{k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')})
    assert desk()['current']['transfer'] is None


def test_office_review_desk_does_not_inherit_executor_session(mcp_db, active):
    from task_center.team_flow import build_team_flow
    token = mcp_db['token']
    ident = active['task_id']
    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    call(token, 'report_step_event', **active, **binding, kind='succeeded', step_id='test',
         summary='两项验证通过', occurred_at=timestamp())
    call(token, 'submit_result', **active, summary='待复核')
    with mcp_db['factory']() as db:
        snapshot = build_team_flow(db, mcp_db['admin'], 'p1')
        desks = {d['id']: d for d in snapshot['desks']}
        assert not desks['admin']['waiting'][0]['sessions']
        assert desks['alice']['waiting'][0]['sessions'][0]['state'] == 'succeeded'


def test_office_replay_keeps_public_transitions_not_heartbeat_duplicates(mcp_db, active):
    from task_center.team_flow import build_team_flow
    token = mcp_db['token']
    ident = active['task_id']
    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    for state in ('running', 'running', 'stopped'):
        call(token, 'report_step_event', **active, **binding, kind=state, step_id='audit',
             summary='读取公开测试' if state=='running' else '停止', occurred_at=datetime.now(UTC).isoformat())
    with mcp_db['factory']() as db:
        snapshot = build_team_flow(db, mcp_db['admin'], 'p1')
        signals = [s for s in snapshot['nodes'][0]['steps'] if s.get('signal')]
        assert [s['signal']['state'] for s in signals] == ['running', 'stopped']
        assert all(s['after']['status']=='in_progress' for s in signals)
        assert active['lease_id'] not in str(signals)


def test_browser_history_is_private_and_does_not_change_tool_result(mcp_db,active):
    from task_center.execution_records import Handoff
    from task_center.feature05 import context
    with mcp_db['factory']() as db:
        task = db.get(Task,active['task_id'])
        for i,user in enumerate(('alice','admin','alice')):
            db.add(Handoff(task_id=task.id,user_id=user,version=task.version,
                           state='received',lease_id='old-lease-'+str(i),
                           evidence={'goal':'snapshot-'+str(i)},created_at=timestamp(-90+i)))
        db.commit()
        result=context(db,mcp_db['alice'],task)['handoff']
        assert result['snapshot']['evidence']['goal']=='snapshot-2'
        assert [h['evidence']['goal'] for h in result['history']]==['snapshot-0']
        assert 'old-lease' not in str(result)
        assert context(db,mcp_db['admin'],task)['handoff'] is None
    assert 'history' not in read_tool(mcp_db['token'],'get_handoff',task_id=active['task_id'])


def test_web_progress_names_follow_public_delivery_and_review(mcp_db):
    from fastapi import Response
    from task_center.feature05 import details
    from task_center.services import TaskService
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        for who, action in [('alice','start'),('alice','submit'),('admin','accept')]:
            task = TaskService(db,mcp_db[who]).action(task['id'],action,dict(
                expected_version=task['version'],summary='交付公开结果',test_evidence='验证通过'))
        for who in ('alice','admin'):
            page = details(task['id'],Response(),db,mcp_db[who])
            progress = page['progress']
            assert progress['names']['alice'] and progress['names']['admin']
            assert progress['delivery']['summary']=='交付公开结果'
            assert progress['delivery']['author']=='alice'
            assert progress['delivery']['review']['by']=='admin'
            assert progress['delivery']['review']['result']=='accept'
            assert 'test_evidence' not in progress['delivery']
        assert 'progress' not in read_tool(mcp_db['token'],'get_execution_status',task_id=task['id'])


def test_subscription_waits_for_device_handoff_even_after_lease_release(mcp_db, active):
    from task_center.automation import subscription_overview
    token = mcp_db['token']
    dispatcher = client(mcp_db, dispatcher=True)
    device = register(token)
    args = stop_args(token, active)

    def dashboard():
        with mcp_db['factory']() as db:
            return subscription_overview(db,mcp_db['alice'],None,None,None)['tasks'][0]

    for expected in ('frozen','ready'):
        if expected=='ready':
            call(token,'confirm_handoff_stop',**args)
        item = dashboard()
        assert item['phase']=='handoff' and item['handoff_state']==expected
        assert bool(item['lease_expires_at']) == (expected=='frozen')
        assert not item['gaps'] and not item['remedies']
        page = dispatch(dispatcher,'get_workbench',{'view':'execute'})['data']
        assert page['counts']['blocked']==1 and page['counts']['ready']==0
        row = page['items'][0]
        assert row['handoff_state']==expected and 'request_run' not in row['allowed_actions']
        assert not row.get('dispatch_device_ids')
    with pytest.raises(AppError) as error:
        call(dispatcher,'request_run',task_id=args['task_id'],expected_version=args['expected_version'],device_id=device['id'])
    assert error.value.code=='HANDOFF_PENDING'
    proof = {k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')}
    call(client(mcp_db),'receive_handoff',**proof,workspace_project_id='p1')
    item = dashboard()
    assert item['phase'] != 'handoff' and item['lease_expires_at'] and item['handoff_state'] is None
