"""区分本人订阅和历史代设，按自然月独立记录投递进度。"""
from alembic import op
import sqlalchemy as sa


revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('report_subscriptions', sa.Column('self_service', sa.Boolean(), nullable=False, server_default='0'))
    op.add_column('report_subscriptions', sa.Column('month_day', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('report_subscriptions', sa.Column('last_month', sa.String()))
    # 仅约束自助订阅。保留原有的团队代设、批量订阅和重复历史记录。
    op.create_index('uq_self_report_subscription', 'report_subscriptions',
                    ['owner_id', 'team_id', 'report_type', 'cadence'],
                    unique=True, sqlite_where=sa.text('self_service = 1'))


def downgrade():
    conn = op.get_bind()
    if conn.execute(sa.text("""
            SELECT 1 FROM report_subscriptions WHERE self_service = 1 OR cadence = 'monthly'
            UNION ALL SELECT 1 FROM report_snapshots WHERE cadence = 'monthly' LIMIT 1
            """)).first():
        raise RuntimeError('已有自助订阅或月报，请从升级前备份恢复，避免旧服务按周报或代设订阅投递。')
    op.drop_index('uq_self_report_subscription', table_name='report_subscriptions')
    for field in ('last_month', 'month_day', 'self_service'):
        op.drop_column('report_subscriptions', field)
