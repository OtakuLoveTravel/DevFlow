from pathlib import Path
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from sqlalchemy import create_engine,inspect
from task_center.core.database import Base

def test_fresh_and_existing_volume_upgrade_preserve_data(tmp_path):
    root=Path(__file__).resolve().parents[1]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/upgrade.sqlite3')
    command.upgrade(cfg,'0001')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role,active) VALUES ('kept','kept@example.local','保留用户','hash','member',1)")
    command.upgrade(cfg,'head')
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT name FROM users WHERE id="kept"').scalar()=='保留用户'
        differences=compare_metadata(MigrationContext.configure(c),Base.metadata)
        assert not differences,differences
        assert c.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
    engine.dispose()
