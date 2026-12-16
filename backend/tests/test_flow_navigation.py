"""A link never reserves a workflow. Recheck both task and template at confirmation."""
import pytest
from sqlalchemy import select
from fastapi import Response
from task_center.core.errors import AppError
from task_center.execution_records import FlowRun, Operation
from task_center.feature05 import details
from task_center.flow_templates import preview_flow
from task_center.services import TaskService
from test_mcp import mcp_db, published_task
from test_orchestration import invoke, template


@pytest.mark.parametrize('change', ['template','task'])
def test_readonly_preview_and_expired_confirmation(mcp_db,change):
    root = published_task(mcp_db)
    version = template(mcp_db)
    actor = mcp_db['admin']
    with mcp_db['factory']() as db:
        view = details(root['id'], Response(), db, actor)
        assert view['can_plan'] and view['manager']
        assert [t['id'] for t in view['templates']] == [version]
        plan = preview_flow(db, actor, version, 'p1', root['id'])
        assert plan['ready'] and plan['task_id'] == root['id']
        assert plan['task_version'] == root['version'] and plan['template_version'] == version
        assert not db.scalar(select(Operation)) and not db.scalar(select(FlowRun))
    args = dict(action='instantiate', target=version, request_id='from-preview')
    ticket = invoke(mcp_db, root, **args)
    if change == 'template':
        template(mcp_db,previous=version,enabled=False)
    else:
        with mcp_db['factory']() as db:
            TaskService(db,mcp_db['alice']).action(root['id'],'start',dict(expected_version=root['version']))
    with pytest.raises(AppError) as exc:
        invoke(mcp_db, root, confirmation=ticket['confirmation'], **args)
    assert exc.value.code == ('PREVIEW_CHANGED' if change=='template' else 'VERSION_CONFLICT')
    with mcp_db['factory']() as db:
        assert not db.scalar(select(FlowRun))
