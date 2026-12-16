from alembic import op
import sqlalchemy as sa

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('integration_subscriptions',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('credential_id', sa.String(), sa.ForeignKey('agent_credentials.id', ondelete='CASCADE'), nullable=False),
        sa.Column('project_id', sa.String(), sa.ForeignKey('projects.id', ondelete='CASCADE'), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.UniqueConstraint('credential_id', 'project_id'))
    op.create_table('integration_receipts',
        sa.Column('subscription_id', sa.String(), sa.ForeignKey('integration_subscriptions.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('event_id', sa.String(), sa.ForeignKey('task_events.id', ondelete='CASCADE'), primary_key=True))


def downgrade():
    op.drop_table('integration_receipts')
    op.drop_table('integration_subscriptions')
