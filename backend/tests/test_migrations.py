from alembic.script import ScriptDirectory
from pathlib import Path
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from sqlalchemy import create_engine,inspect
from task_center.core.database import Base


def test_upgrade_preserves_existing_test_round_and_plain_links(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/work.sqlite3')
    command.upgrade(cfg,'0042')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql('PRAGMA foreign_keys=ON')
        c.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role,active) "
                          "VALUES ('u','u@example.local','保留用户','hash','member',1)")
        c.exec_driver_sql("INSERT INTO teams (id,name,manager_id) VALUES ('t','团队','u')")
        c.exec_driver_sql("INSERT INTO projects (id,name,status) VALUES ('p','项目','active')")
        for ident,kind in [('s','development'),('a','ticket'),('b','bug'),('c','ticket')]:
            c.exec_driver_sql("INSERT INTO tasks(id,number,title,type,project_id,owner_team_id,created_by,"
                              "execution_mode,status,accepted_at) VALUES (?,?,?,?,'p','t','u','standard','accepted','old')",
                              (ident, 'TC-'+ident, '保留'+ident, kind))
        c.exec_driver_sql("INSERT INTO task_links(task_id,source_task_id,test_round) VALUES ('a','s','old'),('b','s',NULL)")
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    command.upgrade(cfg,'head')
    with engine.begin() as c:
        assert c.exec_driver_sql('SELECT stage,source_round FROM task_links ORDER BY task_id').all()==[
            ('test','old'),(None,None)]
        assert c.exec_driver_sql('SELECT count(*) FROM tasks WHERE recorded_by_self=0').scalar()==4
        c.exec_driver_sql("INSERT INTO task_links(task_id,source_task_id,stage,source_round) "
                          "VALUES ('c','a','operations','old')")
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
        assert c.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
    command.downgrade(cfg,'0042')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT test_round FROM task_links ORDER BY task_id').all()==[('old',),(None,),(None,)]
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
        assert c.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
    engine.dispose()

def test_fresh_and_existing_volume_upgrade_preserve_data(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/upgrade.sqlite3')
    command.upgrade(cfg,'0001')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role,active) VALUES ('kept','kept@example.local','保留用户','hash','member',1)")
        c.exec_driver_sql("INSERT INTO availability_periods (id,user_id,start_date,end_date,reason) VALUES ('leave1','kept','2025-06-01','2025-06-02','假期')")
    command.upgrade(cfg,'head')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT gender FROM users WHERE id="kept"').scalar() is None
        assert c.exec_driver_sql('SELECT name FROM users WHERE id="kept"').scalar()=='保留用户'
        assert c.exec_driver_sql("SELECT kind,version,reason FROM availability_periods WHERE id='leave1'").one() == ('leave', 1, '假期')
        differences=compare_metadata(MigrationContext.configure(c),Base.metadata)
        assert not differences,differences
        assert c.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
    engine.dispose()

def test_implementation_migration_only_binds_exact_existing_pair(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/binding.sqlite3')
    command.upgrade(cfg,'0011');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role,active) VALUES ('u','u@example.local','保留','hash','member',1)")
        c.exec_driver_sql("INSERT INTO projects (id,name) VALUES ('p','项目')")
        c.exec_driver_sql("INSERT INTO customers (id,name) VALUES ('c','客户')")
        c.exec_driver_sql("INSERT INTO project_customers (id,project_id,customer_id) VALUES ('link','p','c')")
        for ident,customer in [('exact','c'),('orphan',None)]:
            c.exec_driver_sql("INSERT INTO deployments (id,project_id,customer_id,customer_key,name,environment,status,version,created_by,updated_by) VALUES (?,?,?,?,?,'production','not_deployed',1,'u','u')",(ident,'p',customer,customer or '',ident))
    command.upgrade(cfg,'head')
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT project_customer_id FROM deployments WHERE id='exact'").scalar()=='link'
        assert c.exec_driver_sql("SELECT project_customer_id FROM deployments WHERE id='orphan'").scalar() is None
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    engine.dispose()


def test_0018_existing_task_authorization_is_not_inferred_and_downgrade_preserves_data(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/ai-confirmation.sqlite3')
    command.upgrade(cfg,'0017');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users(id,name,password_hash,role,active) VALUES('old-user','原负责人','hash','admin',1)")
        c.exec_driver_sql("INSERT INTO teams(id,name,manager_id) VALUES('old-team','原团队','old-user')")
        c.exec_driver_sql("INSERT INTO projects(id,name) VALUES('old-project','原项目')")
        c.exec_driver_sql('INSERT INTO tasks(id,number,title,project_id,owner_team_id,created_by,status,version,fields) VALUES(?,?,?,?,?,?,?,?,?)',('old-task','OLD-1','必须保留的真实历史任务','old-project','old-team','old-user','todo',8,'{"agent_execution_allowed":true}'))
        before=c.exec_driver_sql('SELECT id,number,title,status,version,fields FROM tasks').all()
    command.upgrade(cfg,'head')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT version_num FROM alembic_version').scalar()==ScriptDirectory.from_config(cfg).get_current_head()
        assert c.exec_driver_sql('SELECT id,number,title,status,version,fields FROM tasks').all()==before
        assert tuple(c.exec_driver_sql('SELECT ai_execution_confirmed,ai_instructions,ai_confirmed_by,ai_confirmed_at FROM tasks').one())==(0,'',None,None)
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    command.downgrade(cfg,'0017')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT id,number,title,status,version,fields FROM tasks').all()==before
    engine.dispose()


def test_0025_only_migrates_identifiable_personal_consent(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/ai-confirmation.sqlite3')
    command.upgrade(cfg,'0024');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users(id,name,password_hash,role,active) VALUES('old-user','原负责人','hash','admin',1)")
        c.exec_driver_sql("INSERT INTO teams(id,name,manager_id) VALUES('old-team','原团队','old-user')")
        c.exec_driver_sql("INSERT INTO projects(id,name) VALUES('old-project','原项目')")
        c.exec_driver_sql('INSERT INTO tasks(id,number,title,project_id,owner_team_id,created_by,status,version,fields) VALUES(?,?,?,?,?,?,?,?,?)',('old-task','OLD-1','必须保留的真实历史任务','old-project','old-team','old-user','todo',8,'{"agent_execution_allowed":true}'))
        c.exec_driver_sql("UPDATE tasks SET ai_execution_confirmed=1, ai_confirmed_by='old-user', ai_confirmed_at='2026-12-14', ai_instructions='执行验证'")
        c.exec_driver_sql("INSERT INTO tasks(id,number,title,project_id,owner_team_id,created_by,status,version,fields,ai_execution_confirmed,ai_instructions) VALUES('unknown','OLD-2','无确认人','old-project','old-team','old-user','todo',1,'{}',1,'执行验证')")
    command.upgrade(cfg,'0025')
    with engine.connect() as c:
        import json
        rows=dict(c.exec_driver_sql('SELECT id,ai_confirmations FROM tasks').all())
        assert json.loads(rows['old-task'])=={'old-user':{'at':'2026-12-14','instructions':'执行验证'}}
        assert json.loads(rows['unknown'])=={}
    engine.dispose()


def test_delivery_review_upgrade_and_downgrade_preserve_existing_evidence(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location', str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{tmp_path}/reviews.sqlite3')
    command.upgrade(cfg, '0025')
    engine = create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO users(id,name,password_hash,role,active) VALUES('u','负责人','hash','admin',1)")
        conn.exec_driver_sql("INSERT INTO teams(id,name,manager_id) VALUES('g','团队','u')")
        conn.exec_driver_sql("INSERT INTO projects(id,name) VALUES('p','项目')")
        conn.exec_driver_sql("INSERT INTO tasks(id,number,title,project_id,owner_team_id,created_by,status,version) VALUES('t','T','任务','p','g','u','pending_review',2)")
        conn.exec_driver_sql("INSERT INTO deliveries(id,task_id,version,summary,test_evidence,created_by) VALUES('d','t',1,'旧版','未上线','u')")
    command.upgrade(cfg, '0026')
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT delivery_review,delivery_review_hints FROM deliveries').one() == (None, '[]')
    command.downgrade(cfg, '0025')
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT summary,test_evidence FROM deliveries').one() == ('旧版','未上线')
    engine.dispose()
