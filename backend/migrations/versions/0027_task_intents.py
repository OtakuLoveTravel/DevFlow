"""插件操作意图，仅登录本人可以确认。"""
from alembic import op
import sqlalchemy as sa

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'task_intents',
        sa.Column('digest', sa.String(), primary_key=True),
        sa.Column('request_hash', sa.String(), nullable=False),
        sa.Column('parameters_hash', sa.String(), nullable=False),
        sa.Column('credential_id', sa.String(), sa.ForeignKey('agent_credentials.id'), nullable=False),
        sa.Column('user_id', sa.String(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('task_id', sa.String(), sa.ForeignKey('tasks.id'), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('expected_version', sa.Integer(), nullable=False),
        sa.Column('delivery_id', sa.String(), nullable=True),
        sa.Column('expires_at', sa.String(), nullable=False),
        sa.Column('consumed_at', sa.String(), nullable=True),
        sa.UniqueConstraint('credential_id', 'request_hash'),
    )


def downgrade():
    op.drop_table('task_intents')
