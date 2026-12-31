"""交付归属信息及仅代录任务的历史授权引用。"""
from alembic import op
import sqlalchemy as sa
from task_center.integrations import report_index_v1 as v1, report_index_v2 as v2

revision = '0046'
down_revision = '0045'
branch_labels = None
depends_on = None


def _replace(triggers):
    for sql in [*v1.DROP_SQL, *triggers]:
        op.execute(sa.DDL(sql))


def _ensure_transaction():
    if not op.get_context().as_sql:
        db=op.get_bind()
        if db.dialect.name=='sqlite' and not db.connection.driver_connection.in_transaction:
            db.exec_driver_sql('BEGIN IMMEDIATE')


def upgrade():
    _ensure_transaction()
    op.add_column('deliveries', sa.Column('attribution', sa.JSON(), nullable=True))
    _replace(v2.TRIGGERS)


def downgrade():
    _ensure_transaction()
    _replace(v1.CREATE_SQL[:-1])
    op.drop_column('deliveries','attribution')
