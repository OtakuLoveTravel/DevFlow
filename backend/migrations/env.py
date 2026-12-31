from alembic import context
from sqlalchemy import engine_from_config,pool
from task_center.core.database import Base
from task_center import deployment_models, devices
from task_center import models, workbench_models, oauth_models
from task_center import offboarding, feature01, feature08, today_plan, records03, execution_records, content06
from task_center.integrations import activity_store
from task_center.integrations import records
from task_center.entrypoints.mcp import models as mcp_models

config=context.config
target_metadata=Base.metadata
if context.is_offline_mode():
    context.configure(url=config.get_main_option('sqlalchemy.url'),target_metadata=target_metadata,literal_binds=True)
    with context.begin_transaction():context.run_migrations()
else:
    connectable=engine_from_config(config.get_section(config.config_ini_section),prefix='sqlalchemy.',poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection,target_metadata=target_metadata,render_as_batch=True)
        with context.begin_transaction():context.run_migrations()
