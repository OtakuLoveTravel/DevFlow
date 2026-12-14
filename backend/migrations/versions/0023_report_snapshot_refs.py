"""历史列表读取授权引用和元数据，不再扫描各版报告正文。"""
import sqlalchemy as sa
from alembic import op

from task_center.integrations import report_index_v1 as history

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def _ensure_transaction():
    # sqlite3 传统事务模式在第一条 DML 前不会为 DDL 启动事务。把索引、触发器、回填和
    # Alembic 的版本号放在同一事务内，旧数据异常或回填中断后才能重新升级。
    if not op.get_context().as_sql:
        db = op.get_bind()
        if db.dialect.name == 'sqlite' and not db.connection.driver_connection.in_transaction:
            db.exec_driver_sql('BEGIN IMMEDIATE')


def upgrade():
    _ensure_transaction()
    op.create_index(history.INDEX_NAME, 'report_snapshots', list(history.INDEX_COLUMNS))
    op.create_table(
        'report_snapshot_refs',
        sa.Column('snapshot_id', sa.String(), sa.ForeignKey('report_snapshots.id', ondelete='CASCADE',
                                                            onupdate='CASCADE'), primary_key=True),
        sa.Column('data', sa.JSON(), nullable=False),
    )
    for statement in history.CREATE_SQL:
        op.execute(sa.DDL(statement))


def downgrade():
    _ensure_transaction()
    for statement in history.DROP_SQL:
        op.execute(sa.DDL(statement))
    op.drop_table('report_snapshot_refs')
    op.drop_index(history.INDEX_NAME, table_name='report_snapshots')
