"""个人周报独立主体、订阅状态及逐人投递关联。"""
from alembic import op
import sqlalchemy as sa
revision='0010'
down_revision='0009'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('report_snapshots',sa.Column('subject_user_id',sa.String(),nullable=True))
    op.add_column('report_subscriptions',sa.Column('report_type',sa.String(),nullable=False,server_default='team'))
    op.add_column('report_subscriptions',sa.Column('subject_user_ids',sa.JSON(),nullable=False,server_default='[]'))
    op.add_column('report_subscriptions',sa.Column('last_error',sa.Text(),nullable=False,server_default=''))
    op.add_column('report_subscriptions',sa.Column('status',sa.String(),nullable=False,server_default='active'))
    op.add_column('notification_outbox',sa.Column('subscription_id',sa.String(),nullable=True))
    op.add_column('notification_outbox',sa.Column('snapshot_id',sa.String(),nullable=True))


def downgrade():
    for table,column in [('notification_outbox','snapshot_id'),('notification_outbox','subscription_id'),('report_subscriptions','status'),('report_subscriptions','last_error'),('report_subscriptions','subject_user_ids'),('report_subscriptions','report_type'),('report_snapshots','subject_user_id')]:
        with op.batch_alter_table(table) as batch:batch.drop_column(column)
