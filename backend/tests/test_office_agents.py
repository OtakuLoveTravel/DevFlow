"""办公室只按可见任务中的实际领取和上报区分 Agent。"""
from dataclasses import replace

from sqlalchemy import select

from task_center.devices import timestamp
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import ProjectMember
from task_center.office_api import office_snapshot
from task_center.team_flow import build_team_flow
from test_devices import call, client, register
from test_handoff import active, read_tool, stop_args
from test_mcp import mcp_db


def test_office_distinguishes_two_connections_and_preserves_previous_agent(mcp_db, active):
    token = mcp_db['token']
    register(token, name='不可暴露的设备别名')
    ident = active['task_id']
    with mcp_db['factory']() as db:
        node, = office_snapshot(None, None, mcp_db['admin'], db)['nodes']
        assert not node['sessions']
        assert 'last_claim' in node
        first = node['last_claim']
        assert first['actor_id'] == 'alice' and first['agent']['client'] == 'codex'
        assert set(first) == {'actor_id', 'agent', 'at'}
        assert set(first['agent']) == {'key', 'client'}
        assert next(s for s in node['steps'] if s['action']=='start')['agent'] == first['agent']

    binding = read_tool(token, 'get_execution_status', task_id=ident)['binding']
    call(token, 'report_step_event', **active, **binding, kind='running', step_id='test',
         summary='第一轮核对', occurred_at=timestamp())
    args = stop_args(token, active)
    call(token, 'confirm_handoff_stop', **args)
    other = client(mcp_db)
    received = call(other, 'receive_handoff', workspace_project_id='p1',
                    **{k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')})
    register(other, name='后继设备', client='codex')
    with mcp_db['factory']() as db:
        flow = office_snapshot('p1', None, mcp_db['admin'], db)
        node, = flow['nodes']
        second = node['last_claim']
        assert second['actor_id'] == 'alice' and second['agent']['client'] == 'codex'
        assert second['agent']['key'] != first['agent']['key']
        session, = node['sessions']
        assert not session['current'] and session['agent'] == first['agent']
        assert session['actor_id'] == 'alice'
        signal, = [s for s in node['steps'] if s.get('signal')]
        assert signal['agent'] == first['agent']
        steps = {step['action']:step for step in node['steps']}
        assert steps['save_handoff'].get('agent') == first['agent']
        assert steps['confirm_handoff_stop'].get('agent') == first['agent']
        assert steps['receive_handoff'].get('previous_agent') == first['agent']
        assert steps['receive_handoff'].get('agent') == second['agent']
        for private in [active['lease_id'], received['lease_id'], 'main.py', '不可暴露的设备别名',
                        '后继设备', '测试执行Agent', *db.scalars(select(AgentCredential.id))]:
            assert private not in str(flow)
        assert not build_team_flow(db, mcp_db['admin'], 'p1', task_types=['bug'])['nodes']


def test_office_removes_claims_after_revocation_and_keeps_mcp_scope(mcp_db, active):
    with mcp_db['factory']() as db:
        token = issue_credential(db, mcp_db['admin'], dict(
            name='管理工具', user_id='admin', project_ids=['p1'], scopes=['tasks:read','tasks:manage']))['token']
        node, = office_snapshot(None, None, mcp_db['alice'], db)['nodes']
        assert 'last_claim' in node
        assert 'client' not in node['last_claim']['agent']
        mine = node['last_claim']['agent']['key']
        assert office_snapshot('p1', active['task_id'], mcp_db['alice'], db)['nodes'][0]['last_claim']['agent']['key'] == mine
        assert mine not in str(office_snapshot('p1', None, mcp_db['admin'], db))
        delegated = replace(mcp_db['alice'], delegated_by=mcp_db['credential_id'])
        assert 'last_claim' not in office_snapshot(None, None, delegated, db)['nodes'][0]
        db.query(ProjectMember).filter_by(user_id='alice').delete()
        db.commit()
        hidden = office_snapshot(None, None, mcp_db['alice'], db)
        assert not hidden['nodes'] and node['last_claim']['agent']['key'] not in str(hidden)
    scoped = dispatch(token, 'get_team_flow', {'project_id':'p1'})['data']
    assert 'last_claim' not in scoped['nodes'][0]
    assert all('agent' not in s for s in scoped['nodes'][0]['steps'])


def test_web_reassignment_has_previous_and_new_executor_separate_from_operator(mcp_db, active):
    from task_center.services import TaskService

    with mcp_db['factory']() as db:
        db.add(ProjectMember(project_id='p1',user_id='bob',role='member'))
        db.commit()
        TaskService(db, mcp_db['admin']).action(active['task_id'], 'reassign', dict(
            expected_version=active['expected_version'], assignee_id='bob', reason='不公开改派理由'))
        data = office_snapshot('p1', None, mcp_db['admin'], db)
        step = next(s for s in data['nodes'][0]['steps'] if s['action']=='reassign')
        assert step.get('previous_assignee_id') == 'alice'
        assert step.get('receiver_id') == 'bob'
        assert step['actor_id'] == 'admin'
        assert '不公开改派理由' not in str(data)
        assert 'previous_assignee_id' not in str(build_team_flow(db, mcp_db['admin'], 'p1'))


def test_handoff_without_signals_checks_exact_lease_and_ignores_later_pickup(mcp_db, active):
    token = mcp_db['token']
    args = stop_args(token, active)
    call(token, 'confirm_handoff_stop', **args)
    with mcp_db['factory']() as db:
        node, = office_snapshot('p1', None, mcp_db['admin'], db)['nodes']
        steps = {s['action']:s for s in node['steps']}
        assert not node['sessions']
        assert steps['save_handoff'].get('agent') == node['last_claim']['agent']
        assert steps['confirm_handoff_stop'].get('agent') == node['last_claim']['agent']
    other = client(mcp_db)
    received = call(other, 'receive_handoff', workspace_project_id='p1',
                    **{k:args[k] for k in ('task_id','expected_version','handoff_id','clean','commit')})
    call(other, 'release_claim', task_id=active['task_id'], lease_id=received['lease_id'],
         lease_version=received['lease_version'])
    third = client(mcp_db)
    call(third, 'claim_task', task_id=active['task_id'], expected_version=received['version'])
    with mcp_db['factory']() as db:
        node, = office_snapshot('p1', None, mcp_db['admin'], db)['nodes']
        step = next(s for s in node['steps'] if s['action']=='receive_handoff')
        assert node['last_claim']['agent']['key'] not in str(step)
        assert 'lease_id' not in str(node) and received['lease_id'] not in str(node)
