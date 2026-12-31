"""G01。设备结束确认与撤销写租约必须分开，覆盖改派、降权和严格前置。"""
import pytest
from sqlalchemy import select

from task_center.api import patch_user
from task_center.automation import subscription_overview
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.dependency_replacement import Replacement, replace
from task_center.devices import Device, RunRequest, request_run, timestamp
from task_center.entrypoints.mcp.models import TaskLease
from task_center.entrypoints.mcp.service import issue_credential
from task_center.execution_records import Handoff
from task_center.models import Delivery, ProjectMember, Task, TaskDependency, TaskEvent, User
from task_center.orchestration import execution_policy
from task_center.personal_work import SubmitOwn, handle_own
from task_center.services import TaskService
from test_devices import KEY, action as device_action, call, check_error, register
from test_handoff import read_tool
from test_mcp import mcp_db, published_task
from test_orchestration import act, invoke


def perform(service, row, action, **args):
    return service.action(row['id'], action, dict(expected_version=row['version'], **args))


def assign(service, row):
    return perform(service, row, 'reassign', assignee_id='bob', collaborator_ids=[], reason='人员调整')


def claim(ctx, device, row, *, report=True):
    ident = row['id']
    with ctx['factory']() as db:
        req = request_run(ident, dict(device_id=device['id'], expected_version=row['version'],
                                      request_id='dispatch'), db, ctx['alice'])
    lease = call(ctx['token'], 'claim_task', task_id=ident, expected_version=row['version'],
                 device_key=KEY, run_request_id=req['id'])
    if report:
        status = read_tool(ctx['token'], 'get_execution_status', task_id=ident)
        call(ctx['token'], 'report_step_event', task_id=ident, expected_version=status['version'],
             lease_id=lease['lease_id'], **status['binding'], step_id='test', kind='running',
             summary='复核进行中', occurred_at=timestamp())
    return req, lease


def prepare(ctx):
    device = register(ctx['token'])
    old = published_task(ctx, title='来源')
    alt = published_task(ctx, title='替代')
    with ctx['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        lead, worker = TaskService(db, ctx['admin']), TaskService(db, ctx['alice'])

        def approve(source):
            started = perform(worker, source, 'start')
            return perform(lead, perform(worker, started, 'submit', summary='样表'), 'accept')

        old, alt = approve(old), approve(alt)
        draft = lead.create_task(dict(
            title='复核订单', type='development', project_id='p1', owner_team_id='team1',
            assignee_id='alice', acceptor_id='admin', dependency_ids=[old['id']],
            strict_dependency_ids=[old['id']], acceptance_criteria='复核样表',
            deliverable='列序清单', due_date='2027-01-12'))
        row = perform(worker, perform(lead, draft, 'publish'), 'set_ai_execution',
                      ai_execution_confirmed=True, ai_instructions='复核样表和列序并反馈')
    return device, old, alt, row


def swap(db, actor, row, old, alt):
    return replace(db, actor, row['id'], Replacement(
        expected_version=row['version'], old_dependency_id=old['id'], new_dependency_id=alt['id'],
        replacement_version=alt['version'], reason='替代样本已核对', request_id='swap'))


def recover(ctx, row):
    ack = act(ctx, row, action='verify_stop', reason='已核验原设备停止并同步', stopped_clean_pushed=True)
    assert ack['state'] == 'execution_stopped'
    reset = act(ctx, row, action='flow_reset', reason='主管核实后恢复办理')
    assert reset['state'] == 'flow_reset' and reset['attempt'] == ack['attempt']


@pytest.mark.parametrize('report', [True, False], ids=['reported', 'silent'])
@pytest.mark.parametrize('mode', ['stay', 'change', 'viewer', 'released'])
@pytest.mark.parametrize('expired', [False, True], ids=['live', 'expired'])
def test_device_handoff_matrix(mcp_db, mode, expired, report):
    ctx = mcp_db
    device, old, alt, row = prepare(ctx)
    key = row['id']
    req, lease = claim(ctx, device, row, report=report)
    if mode == 'released':
        call(ctx['token'], 'release_claim', task_id=key, lease_id=lease['lease_id'],
             lease_version=lease['lease_version'])
    with ctx['factory']() as db:
        lead = TaskService(db, ctx['admin'])
        db.get(Device, device['id']).last_seen_at = timestamp(-7200)
        if expired:
            db.get(TaskLease, lease['lease_id']).expires_at = timestamp(-10)
        db.commit()
        delivery = lead.list_deliveries(old['id'])[0]
        returned = perform(lead, old, 'return_accepted', delivery_id=delivery['id'], reason='替换来源')
        perform(lead, returned, 'cancel', reason='原单终止')
        assert lead.get_task(key)['dependency_round_blocked']
        if mode == 'viewer':
            patch_user('alice', dict(role='viewer'), ctx['admin'], db)
        current = lead.get_task(key, include_prerequisites=True)
        # 已上报且过期的尝试在变更前就需要核实。静默设备在改派时记录中断。
        pending_before_change = mode == 'change' and expired and report
        if mode == 'viewer' or pending_before_change:
            check_error('CONTROL_PENDING', assign, lead, current)
            db.rollback()
        elif mode == 'change' or mode == 'released':
            current = assign(lead, current)
        assert db.get(RunRequest, req['id']).status == 'claimed'
        if mode != 'released':
            assert current['execution_reserved'] and not current.get('can_replace_dependency')
            if mode != 'viewer':
                check_error('HANDOFF_BLOCKED', swap, db, ctx['admin'], current, old, alt)
            else:
                check_error('ASSIGNMENT_BLOCKED', swap, db, ctx['admin'], current, old, alt)
            db.rollback()
            task = db.get(Task, key)
            policy = execution_policy(db, task)
            assert task.status == 'in_progress' and task.version == current['version']
            assert not db.scalar(select(Delivery.id).where(Delivery.task_id == key))
            assert db.scalar(select(TaskDependency.depends_on_id).filter_by(task_id=key)) == old['id']
            assert not db.scalar(select(Handoff.id).filter_by(task_id=key))
            assert not db.scalar(select(TaskEvent.id).filter_by(task_id=key, action='execution_stopped'))
            if mode == 'stay':
                return
            assert policy['stop_requested'] and policy['route'] == 'manual'
            assert policy['active_lease'] == pending_before_change
        else:
            assert not current['execution_reserved']
    if mode != 'released':
        recover(ctx, current)
    with ctx['factory']() as db:
        lead = TaskService(db, ctx['admin'])
        row = lead.get_task(key)
        if row['assignee_id'] != 'bob':
            row = assign(lead, row)
        assert not row['execution_reserved']
        changed = swap(db, ctx['admin'], row, old, alt)
        assert changed['dependency_ids'] == [alt['id']]
        bob = principal_for_user(db.get(User, 'bob'))
        result = handle_own(db, bob, key, SubmitOwn(expected_version=changed['version'],
                            request_id='new-delivery', summary='接手后完成复核'))
        assert result['status'] == 'pending_review'
        assert db.query(Delivery).filter_by(task_id=key).count() == 1


def ordinary_device(ctx):
    device = register(ctx['token'])
    device_action(ctx, device, 'automatic')
    row = published_task(ctx)
    with ctx['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        ctx['bob'] = principal_for_user(db.get(User, 'bob'))
    return call(ctx['token'], 'claim_task', task_id=row['id'], expected_version=row['version'],
                device_key=KEY)


def test_revoke_without_steps_then_verify_once_before_claim_and_submit(mcp_db):
    """自动领取、没有运行步骤也须核实。新一轮不能被上一轮的停机标记误拦。"""
    ctx = mcp_db
    lease = ordinary_device(ctx)
    tid = lease['id']
    with ctx['factory']() as db:
        row = assign(TaskService(db, ctx['admin']), lease)
        assert not db.get(TaskLease, lease['lease_id']).active
        assert not db.scalar(select(RunRequest.id).filter_by(task_id=tid))
        assert row['execution_reserved']
        bob = TaskService(db, ctx['bob'])
        row = perform(bob, row, 'set_ai_execution', ai_execution_confirmed=True,
                      ai_instructions='收到接手确认后继续执行')
        for item in [row, bob.get_task(tid), *bob.list_tasks()]:
            assert item['execution_reserved'] and not item['dependency_blocked']
            assert not {'submit', 'submit_own', 'progress', 'reassign'}.intersection(item['allowed_actions'])
        check_error('CONTROL_PENDING', perform, bob, row, 'submit', summary='尝试提前送验')
        db.rollback()
        check_error('EXECUTION_RESERVED', handle_own, db, ctx['bob'], tid, SubmitOwn(
            expected_version=row['version'], request_id='early', summary='尝试快捷送验'))
        token = issue_credential(db, ctx['admin'], dict(
            name='乙执行设备', user_id='bob', project_ids=['p1'],
            scopes=['tasks:read','tasks:claim','tasks:write','results:submit']))['token']
    with pytest.raises(AppError) as stale:
        call(ctx['token'], 'update_progress', task_id=tid, expected_version=row['version'],
             lease_id=lease['lease_id'], progress=10)
    assert stale.value.code in ('NOT_FOUND', 'LEASE_EXPIRED')
    new_device = register(token)
    device_action(ctx, new_device, 'automatic', 'bob')
    assert not read_tool(token, 'list_my_tasks')['items'][0]['dispatch']['available']
    assert 'claim_task' not in read_tool(token, 'get_task', task_id=tid)['allowed_actions']
    claim_args = dict(task_id=tid, expected_version=row['version'], device_key=KEY)
    check_error('CONTROL_PENDING', call, token, 'claim_task', **claim_args)
    with ctx['factory']() as db:
        for short in (False, True):
            stage, = subscription_overview(db, ctx['bob'], 'p1', None, None, stages_only=short)['tasks']
            assert stage['phase'] == 'blocked' and '原设备' in stage['blocked_reason']
            if not short:
                assert not stage['dispatch_device_ids'] and 'submit_own' not in stage['allowed_actions']
        check_error('CONTROL_PENDING', request_run, tid, dict(
            device_id=new_device['id'], expected_version=row['version'], request_id='early'), db, ctx['bob'])
    check_error('STOP_REQUIRED', act, ctx, row, action='verify_stop', reason='未确认', stopped_clean_pushed=False)
    check_error('STOP_REQUIRED', act, ctx, row, action='flow_reset', reason='尚未核实')
    args = dict(action='verify_stop', request_id='verify', reason='已人工核对', stopped_clean_pushed=True)
    preview = invoke(ctx, row, **args)
    confirmed = dict(args, confirmation=preview['confirmation'])
    result = invoke(ctx, row, **confirmed)
    assert invoke(ctx, row, **confirmed) == result
    check_error('STOP_REQUIRED', act, ctx, row, 'bob', action='flow_reset', reason='接手人无权恢复')
    check_error('CONTROL_PENDING', call, token, 'claim_task', **claim_args)
    act(ctx, row, action='flow_reset', reason='主管确认')
    assert read_tool(token, 'list_my_tasks')['items'][0]['dispatch']['available']
    new = call(token, 'claim_task', **claim_args)
    assert new['lease_id'] != lease['lease_id']
    call(token, 'release_claim', task_id=tid, lease_id=new['lease_id'], lease_version=new['lease_version'])
    with ctx['factory']() as db:
        assert not TaskService(db, ctx['bob']).get_task(tid)['execution_reserved']
        submission = SubmitOwn(expected_version=new['version'], request_id='done', summary='本轮交付')
        for _ in range(2):
            assert handle_own(db, ctx['bob'], tid, submission)['status'] == 'pending_review'
        assert db.query(Delivery).filter_by(task_id=tid).count() == 1
        for name in ('execution_stop', 'execution_stopped', 'flow_reset'):
            event = db.scalars(select(TaskEvent).filter_by(task_id=tid, action=name)).one()
            assert event.details['attempt'] == result['attempt']


@pytest.mark.parametrize('mode', ['reassign', 'viewer'])
def test_interruption_rolls_back_with_assignment(mcp_db, mode):
    ctx = mcp_db
    lease = ordinary_device(ctx)
    tid = lease['id']
    with ctx['factory']() as db:
        loaded = db.get(TaskLease, lease['lease_id'])
        if mode == 'viewer':
            check_error('VALIDATION_ERROR', patch_user, 'alice', dict(role='viewer', skills='非法'),
                        ctx['admin'], db)
        else:
            db.info['defer_commit'] = True
            assert assign(TaskService(db, ctx['admin']), lease)['execution_reserved']
        assert not loaded.active and db.scalar(select(TaskEvent.id).filter_by(task_id=tid, action='execution_stop'))
        db.rollback()
    with ctx['factory']() as db:
        task = db.get(Task, tid)
        assert task.assignee_id == 'alice' and task.version == lease['version']
        assert db.get(TaskLease, lease['lease_id']).active
        assert not execution_policy(db, task)['route']
        assert not db.scalar(select(TaskEvent.id).filter_by(task_id=tid, action='execution_stop'))
        if mode == 'viewer':
            patch_user('alice', dict(role='viewer'), ctx['admin'], db)
            patch_user('alice', dict(role='member'), ctx['admin'], db)
            assert TaskService(db, ctx['admin']).get_task(tid)['execution_reserved']
            assert execution_policy(db, task)['stop_requested']


@pytest.mark.parametrize('released', [False, True])
def test_legacy_reporting_client_matches_only_current_attempt(mcp_db, released):
    ctx = mcp_db
    task = published_task(ctx)
    tid = task['id']
    token = ctx['token']
    original = call(token, 'claim_task', task_id=tid, expected_version=task['version'])
    status = read_tool(token, 'get_execution_status', task_id=tid)
    call(token, 'report_step_event', task_id=tid, expected_version=status['version'],
         lease_id=original['lease_id'], **status['binding'], step_id='one', kind='running',
         summary='核对来源', occurred_at=timestamp())
    row = original
    if released:
        call(token, 'release_claim', task_id=tid, lease_id=original['lease_id'],
             lease_version=original['lease_version'])
        row = call(token, 'claim_task', task_id=tid, expected_version=status['version'])
        assert row['lease_id'] != original['lease_id']
    with ctx['factory']() as db:
        db.add(ProjectMember(project_id='p1', user_id='bob', role='member'))
        db.commit()
        current = assign(TaskService(db, ctx['admin']), row)
        assert current['execution_reserved'] is (not released)
        assert execution_policy(db, db.get(Task, tid))['stop_requested'] is (not released)
