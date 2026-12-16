import pytest
from test_mcp import mcp_db, published_task
from task_center.core.errors import AppError
from task_center.flow_events import list_flow_events
from task_center.models import TaskEvent


def test_transaction(mcp_db):
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        def read(cursor=None):
            return list_flow_events(db, mcp_db['alice'], 'p1', cursor, 1)
        first = read()
        cursor = first['next_cursor']
        db.add(TaskEvent(task_id=task['id'], actor_id='alice', action='rollback'))
        db.flush()
        db.rollback()
        assert not read(cursor)['items']
        db.rollback()
        for action in ['start', 'progress']:
            db.add(TaskEvent(task_id=task['id'], actor_id='alice', action=action))
        db.commit()
        page = read(cursor)
        assert page['has_more'] and page['items'] == read(cursor)['items']
        assert read(page['next_cursor'])['items'][0]['action'] == 'progress'
        with pytest.raises(AppError):
            read('invalid')


def test_evidence_and_cursor_scope(mcp_db):
    from task_center.integrations.activity_store import Activity
    from task_center.models import now
    from task_center.team_flow import build_team_flow
    task = published_task(mcp_db)
    with mcp_db['factory']() as db:
        actor = mcp_db['alice']
        cursor = build_team_flow(db, actor, 'p1')['cursor']
        activity = Activity(task_id=task['id'], actor_id=actor.id, project_id='p1', source='manual',
                            kind='ci', event_id='ci-1', occurred_at=now(), evidence_ref='private-sample')
        db.add(activity)
        db.commit()
        page = list_flow_events(db, actor, 'p1', cursor)
        assert page['items'][0]['action'] == 'activity.ci'
        assert 'private-sample' not in str(page)
        with pytest.raises(AppError):
            list_flow_events(db, mcp_db['admin'], 'p1', cursor)
        activity.version += 1
        activity.task_id = None
        db.commit()
        assert not list_flow_events(db, actor, 'p1', cursor)['items']


def test_0033_upgrade_downgrade():
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect
    path = Path(__file__).parents[1] / 'migrations/versions/0033_feature03.py'
    spec = importlib.util.spec_from_file_location('migration03', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with create_engine('sqlite://').begin() as conn:
        migration.op = Operations(MigrationContext.configure(conn))
        sql = conn.exec_driver_sql
        sql('CREATE TABLE task_events(id TEXT PRIMARY KEY, created_at TEXT)')
        sql("INSERT INTO task_events VALUES('old','1')")
        migration.upgrade()
        sql("INSERT INTO task_events VALUES('new','2')")
        assert sql('SELECT event_id FROM flow_refs ORDER BY seq').scalars().all() == ['old','new']
        migration.downgrade()
        sql("INSERT INTO task_events VALUES('after','3')")
        assert inspect(conn).get_table_names() == ['task_events']


def test_mcp_cursor_is_bound_to_credential(mcp_db):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    published_task(mcp_db)
    with mcp_db['factory']() as db:
        def key(name):
            return issue_credential(db, mcp_db['admin'], dict(
                name=name, user_id='admin', project_ids=['p1'], scopes=['tasks:manage','tasks:read']))['token']
        one, two = key('one'), key('two')
        snapshot = dispatch(one, 'get_team_flow', {'project_id':'p1'})['data']
        cursor = snapshot['cursor']
        node = snapshot['nodes'][0]
        result = dispatch(one,'get_node_activity',dict(project_id='p1',run_id=node['run_id'],node_id=node['id']))['data']
        assert result['id']==node['id'] and result['as_of'] >= snapshot['as_of']
        args = {'run_id':'p1','cursor':cursor}
        assert dispatch(one, 'list_flow_events', args)['data']['items'] == []
        with pytest.raises(AppError):
            dispatch(two, 'list_flow_events', args)
