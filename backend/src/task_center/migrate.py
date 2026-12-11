from datetime import datetime,timezone
from pathlib import Path
import sqlite3
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from task_center.core.database import engine,DATA_DIR

def migrate():
    root=Path(__file__).resolve().parents[2]
    cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',str(engine.url))
    # Startup migrations never overwrite a previously populated volume without backup.
    if inspect(engine).has_table('users'):
        with engine.connect() as conn:
            current=conn.exec_driver_sql('SELECT version_num FROM alembic_version').scalar() if inspect(engine).has_table('alembic_version') else None
        from alembic.script import ScriptDirectory
        if current!=ScriptDirectory.from_config(cfg).get_current_head():
            path=DATA_DIR/'backups'/('pre-migration-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.sqlite3')
            with sqlite3.connect(engine.url.database) as src,sqlite3.connect(path) as dst:src.backup(dst)
    command.upgrade(cfg,'head')
