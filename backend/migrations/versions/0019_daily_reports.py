"""报告周期隔离。存量订阅、快照均为周报，投递时间和开关原样保留。"""
from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade():
    for table in ('report_snapshots', 'report_subscriptions'):
        op.add_column(table, sa.Column('cadence', sa.String(), nullable=False, server_default='weekly'))
    op.add_column('report_subscriptions', sa.Column('last_day', sa.String()))
    op.add_column('report_subscriptions', sa.Column('resumed_on', sa.String()))


def downgrade():
    # Older services would treat daily records as weeklies and send them again.
    for table in ('report_snapshots', 'report_subscriptions'):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} WHERE cadence='daily' LIMIT 1")).first():
            raise RuntimeError('已有日报，请从升级前备份恢复，避免旧服务按周报投递。')
    op.drop_column('report_subscriptions', 'resumed_on')
    op.drop_column('report_subscriptions', 'last_day')
    for table in ('report_snapshots', 'report_subscriptions'):
        op.drop_column(table, 'cadence')
