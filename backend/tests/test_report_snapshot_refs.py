"""历史列表读取授权引用，正文仍由具体版本请求按需读取。"""
import json
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError

from task_center.core.security import principal_for_user
from task_center.integrations.daily_reporting import DailyScope
from task_center.integrations.records import ReportSnapshot
from task_center.integrations.report_authorization import history_rows
from test_extended import ext_ctx


def sample():
    return {
        'tasks': [{'id': 't', 'project_id': 'p', 'description': '不复制到列表',
                   'attachments': [{'id': 'f', 'name': '未公开材料'}]}],
        'by_project': [{'project_id': 'p', 'label': '不复制到列表'}],
        'worklogs': [{'id': 'w', 'user_id': 'u', 'task_id': 't', 'note': '不复制到列表'}],
        '_project_ids': ['p'],
        'subject_user_name': '甲',
        'narrative': '内容' * 50000,
    }


@pytest.fixture
def reports_db(tmp_path):
    home = Path(__file__).parents[1]
    cfg = Config(str(home/'alembic.ini'))
    cfg.set_main_option('script_location', str(home/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{tmp_path}/reports.db')
    command.upgrade(cfg, '0022')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    yield cfg, engine
    engine.dispose()


def test_upgrade_backfills_compact_references_without_touching_originals(reports_db):
    cfg, engine = reports_db
    raw = json.dumps(sample(), ensure_ascii=False)
    with engine.begin() as db:
        db.exec_driver_sql("""
          INSERT INTO report_snapshots (id,snapshot_key,team_id,week_start,cutoff,data,created_by,created_at)
          VALUES (?,?,'team','2026-12-07','2026-12-09',?,'u','2026-12-09')
        """, [('a', 'one', raw), ('b', 'two', '{}')])
        before = db.exec_driver_sql('SELECT rowid,* FROM report_snapshots ORDER BY rowid').all()
    command.upgrade(cfg, 'head')
    with engine.connect() as db:
        refs = dict(db.exec_driver_sql('SELECT snapshot_id, data FROM report_snapshot_refs').all())
        assert set(refs) == {'a', 'b'}
        assert len(refs['a']) < 450
        assert json.loads(refs['a']) == {
            'tasks': [{'id': 't', 'project_id': 'p', 'attachments': [{'id': 'f'}]}],
            'worklogs': [{'id': 'w', 'task_id': 't', 'user_id': 'u'}],
            'by_project': [{'project_id': 'p'}],
            '_team_project_ids': None, '_project_ids': ['p'],
            'subject_user_name': '甲', '_has_subject_name': 1,
        }
        assert json.loads(refs['b']) == {
            'tasks': [], 'worklogs': [], 'by_project': [], '_team_project_ids': None,
            '_project_ids': None, '_has_subject_name': 0, 'subject_user_name': None,
        }
        assert db.exec_driver_sql('SELECT rowid,* FROM report_snapshots ORDER BY rowid').all() == before
        assert db.exec_driver_sql('PRAGMA integrity_check').scalar() == 'ok'
        assert not db.exec_driver_sql('PRAGMA foreign_key_check').all()
    command.downgrade(cfg, '0022')
    with engine.connect() as db:
        assert not db.exec_driver_sql("SELECT name FROM sqlite_master WHERE name LIKE 'report_snapshot_refs%'"
                                      " OR name='ix_report_snapshots_history'").all()
        assert db.exec_driver_sql('SELECT rowid,* FROM report_snapshots ORDER BY rowid').all() == before


def test_interrupted_backfill_rolls_back_ddl_and_can_be_retried(reports_db):
    cfg, engine = reports_db
    with engine.begin() as db:
        db.exec_driver_sql("""
          INSERT INTO report_snapshots (id,snapshot_key,team_id,week_start,cutoff,data,created_by,created_at)
          VALUES ('a','one','team','2026-12-07','2026-12-09',?,'u','2026-12-09')
        """, (json.dumps({'tasks': ['legacy']}),))
    with pytest.raises(OperationalError, match='malformed JSON'):
        command.upgrade(cfg, '0023')
    with engine.begin() as db:
        assert db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == '0022'
        assert not db.exec_driver_sql("SELECT name FROM sqlite_master WHERE name LIKE 'report_snapshot_refs%'"
                                      " OR name='ix_report_snapshots_history'").all()
        db.exec_driver_sql("UPDATE report_snapshots SET data='{}' WHERE id='a'")
    command.upgrade(cfg, '0023')
    with engine.connect() as db:
        assert db.exec_driver_sql('SELECT snapshot_id FROM report_snapshot_refs').scalar() == 'a'


@pytest.mark.parametrize('cadence', ['weekly', 'monthly', 'daily'])
def test_history_uses_covering_index_without_reading_any_document(ext_ctx, cadence):
    db, admin, *_ = ext_ctx
    for index in range(4):
        db.add(ReportSnapshot(id=str(index), team_id='team', subject_user_id=None,
                              snapshot_key=f'key-{index}', week_start='2026-12-07',
                              cadence=cadence, revision=index + 1, data={'_project_ids': [], 'tasks': [],
                                                                       'body': 'x' * 100000},
                              cutoff='2026-12-09', created_by=admin.id, created_at='2026-12-09'))
    db.commit()
    statements = []

    def capture(conn, cursor, sql, params, context, many):
        if 'from report_snapshots' in sql.lower():
            statements.append((sql, params))

    event.listen(db.get_bind(), 'before_cursor_execute', capture)
    try:
        if cadence == 'daily':
            rows = DailyScope(db, principal_for_user(admin), 'team', 'team', None).history()
            assert [r['revision'] for r in rows] == [4, 3, 2, 1]
        else:
            rows = history_rows(db, 'team', None, cadence)
            assert [r.revision for r in rows] == [4, 3, 2, 1]
    finally:
        event.remove(db.get_bind(), 'before_cursor_execute', capture)
    assert len(statements) == 1
    sql, params = statements[0]
    assert 'report_snapshots.data' not in sql and 'json_each' not in sql
    plan = db.connection().exec_driver_sql('EXPLAIN QUERY PLAN ' + sql, params).all()
    assert any('COVERING INDEX ix_report_snapshots_history' in r[-1] for r in plan)


def test_new_changed_and_deleted_documents_update_references(ext_ctx):
    db, admin, *_ = ext_ctx
    db.add(ReportSnapshot(id='one', snapshot_key='key', week_start='2026-12-07', team_id='team',
                          data=sample(), created_by=admin.id, cutoff='2026-12-09'))
    db.commit()

    def refs():
        return history_rows(db, 'team', None, 'weekly')[0].data

    assert refs()['tasks'][0]['attachments'] == [{'id': 'f'}]
    value = json.dumps({'tasks': [{'id': 'new'}], '_team_project_ids': ['new'], 'subject_user_name': None})
    db.connection().exec_driver_sql('UPDATE report_snapshots SET data=? WHERE id=?', (value, 'one'))
    assert refs()['_team_project_ids'] == ['new']
    assert refs()['_has_subject_name'] and refs()['subject_user_name'] is None
    db.rollback()
    assert refs()['tasks'][0]['id'] == 't'
    db.connection().exec_driver_sql("UPDATE report_snapshots SET id='two' WHERE id='one'")
    assert refs()['tasks'][0]['id'] == 't'
    db.connection().exec_driver_sql("DELETE FROM report_snapshots WHERE id='two'")
    assert db.connection().exec_driver_sql('SELECT count(*) FROM report_snapshot_refs').scalar() == 0
