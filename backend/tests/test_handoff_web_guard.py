import pytest
from task_center.services import TaskService
from task_center.core.errors import AppError
from test_handoff import active, stop_args, call
from test_mcp import mcp_db


@pytest.mark.parametrize('state', ['frozen', 'ready'])
def test_web_progress_cannot_strand_handoff(mcp_db, active, state):
    token = mcp_db['token']
    args = stop_args(token, active)
    if state == 'ready':
        call(token, 'confirm_handoff_stop', **args)
    with mcp_db['factory']() as db, pytest.raises(AppError) as error:
        TaskService(db, mcp_db['alice']).action(active['task_id'], 'progress',
            {'expected_version':active['expected_version'], 'progress':35})
    assert error.value.code == 'HANDOFF_BLOCKED'


def test_root_waits_for_flow_dependencies(mcp_db):
    from test_orchestration import act, template, published_task
    from task_center.models import Task
    root = published_task(mcp_db)
    act(mcp_db, root, action='instantiate', target=template(mcp_db))
    with mcp_db['factory']() as db, pytest.raises(AppError) as error:
        task = db.get(Task, root['id'])
        TaskService(db, mcp_db['alice']).action(task.id, 'start', {'expected_version':task.version})
    assert error.value.code == 'DEPENDENCY_BLOCKED'


def test_office_shows_pinned_flow_role_and_waiting_root(mcp_db):
    from test_orchestration import act, template, published_task
    from task_center.team_flow import build_team_flow
    root = published_task(mcp_db)
    act(mcp_db, root, action='instantiate', target=template(mcp_db))
    with mcp_db['factory']() as db:
        snapshot = build_team_flow(db,mcp_db['admin'],'p1')
        root_node = next(n for n in snapshot['nodes'] if n['id']==root['id'])
        assert root_node['blocked'] and root_node['position']=='主管'
        assert len([n for n in snapshot['nodes'] if n['mode']=='hybrid'])==2
        assert root['id'] in snapshot['decisions']
