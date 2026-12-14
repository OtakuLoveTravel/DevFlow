"""项目创建时刻只由服务器记录。老项目不虚构日期，可按原入库顺序回退。"""
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, update

from test_api import api_ctx
from task_center.models import Customer, Project, ProjectMember, ProjectCustomer


def test_creation_time_is_immutable_and_follows_project_visibility(api_ctx):
    client, login, _, _ = api_ctx
    login('admin')
    url = '/api/v1/projects'
    created = client.post(url, json={'name': '新建协作项目', 'created_at': '2099-01-01'}).json()
    stamp = created['created_at']
    assert datetime.fromisoformat(stamp).utcoffset().total_seconds() == 0
    updated = client.patch(url+'/'+created['id'], json={
        'name': '修改名称', 'created_at': '2000-01-01', 'status': 'paused'
    }).json()
    assert updated['created_at'] == stamp
    for projects in (client.get(url).json(), client.get('/api/v1/bootstrap').json()['projects']):
        assert next(p for p in projects if p['id'] == created['id'])['created_at'] == stamp
    login('alice')
    assert [p['id'] for p in client.get(url).json()] == ['project']


def test_related_rows_are_batched_and_legacy_order_is_not_uuid_order(api_ctx):
    client, login, factory, _ = api_ctx
    login('alice')
    with factory() as db:
        engine = db.get_bind()
        db.add(Customer(id='c', name='项目排序演示'))
        legacy = [f'p-{i:02}' for i in reversed(range(83))]
        db.add_all(Project(id=i, name=i) for i in legacy)
        db.flush()
        db.execute(update(Project).where(Project.id.in_(legacy)).values(created_at=None))
        for i in legacy:
            db.add(ProjectMember(project_id=i, user_id='alice', role='manager'))
        db.add(ProjectCustomer(project_id=legacy[0], customer_id='c', git_branch='main'))
        db.commit()
    statements = []
    def count_queries(conn, cursor, sql, parameters, context, many):
        if sql.lstrip().upper().startswith('SELECT'):
            statements.append(sql)
    event.listen(engine, 'before_cursor_execute', count_queries)
    try:
        rows = client.get('/api/v1/projects').json()
        assert len(statements) <= 8
        statements.clear()
        initial = client.get('/api/v1/bootstrap').json()
        assert len(statements) <= 14
    finally:
        event.remove(engine, 'before_cursor_execute', count_queries)
    assert initial['projects'] == rows
    assert set(initial['user']['managed_project_ids']) == set(legacy)
    assert initial['user']['managed_team_ids'] == []
    assert initial['project_customers'] == next(r for r in rows if r['id'] == legacy[0])['customer_links']
    assert [r['id'] for r in rows if r['created_at'] is None] == legacy
    by_id = {p['id']: p for p in rows}
    assert 'secret' not in by_id
    assert by_id[legacy[0]]['manager_ids'] == ['alice']
    assert by_id[legacy[0]]['customer_links'][0]['git_branch'] == 'main'
    assert by_id[legacy[-1]]['customer_links'] == []
    assert by_id['project']['team_ids'] == ['team']
    assert {m['user_id'] for m in by_id['project']['members']} == {'alice','bob','admin'}


def test_0022_does_not_guess_creation_time_from_status_or_manager_changes(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location', str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{tmp_path}/project-upgrade.db')
    command.upgrade(cfg, '0021')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO projects (id,name,status) VALUES ('z','先建','paused'), ('a','后建','active')")
    command.upgrade(cfg, 'head')
    with engine.connect() as connection:
        assert connection.exec_driver_sql(
            'SELECT id, status, created_at FROM projects ORDER BY rowid DESC'
        ).all() == [('a','active',None), ('z','paused',None)]
        assert connection.exec_driver_sql('PRAGMA integrity_check').scalar() == 'ok'
    command.downgrade(cfg, '0021')
    with engine.connect() as connection:
        assert connection.exec_driver_sql('SELECT id FROM projects ORDER BY rowid').scalars().all() == ['z','a']
    engine.dispose()
