"""Read-only office views. Task visibility is enforced by the shared task service."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from task_center.core.database import get_db
from task_center.core.security import Principal, get_principal

router = APIRouter(prefix='/api/v1')


@router.get('/office/environment')
def environment(actor: Principal = Depends(get_principal)) -> dict:
    from task_center.office_environment import office_environment

    return office_environment()


@router.get('/team-flow')
def office_snapshot(
    project_id: str | None = Query(default=None, min_length=1),
    task_id: str | None = Query(default=None, min_length=1),
    actor: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    from task_center.team_flow import build_team_flow

    snapshot = build_team_flow(db, actor, project_id, task_id=task_id, include_activity=True)
    if not actor.agent_id:
        from task_center.office_roster import attach_roster
        attach_roster(db, actor, snapshot, project_id, existing_only=task_id is not None)
    snapshot['viewer_id'] = actor.id
    from task_center.execution_status import public_execution_status

    own = next((desk for desk in snapshot['desks'] if desk['id'] == actor.id), None)
    if own:
        items = [own['current'], *own['parallel'], *own['queue'], *own['waiting']]
        tasks = {item['id']: item for item in items if item and item['role'] == 'execute'}
        for task_id, summary in public_execution_status(db, tasks, actor).items():
            tasks[task_id]['execution'] = summary
    return snapshot


@router.get('/team-flow/{project_id}/{run_id}/{node_id}')
def node_activity(project_id: str, run_id: str, node_id: str,
                  actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    from task_center.team_flow import get_node_activity
    return get_node_activity(db, actor, project_id, run_id, node_id)
