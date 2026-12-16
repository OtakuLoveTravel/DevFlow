"""Codex 单任务限时接力。升级不推断旧凭证授权。"""
from alembic import op
import sqlalchemy as sa

revision = '0037'
down_revision = '0036'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('codex_relays',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('intent_digest', sa.String, unique=True, nullable=False),
        sa.Column('task_id', sa.String, sa.ForeignKey('tasks.id'), nullable=False),
        sa.Column('user_id', sa.String, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('project_id', sa.String, nullable=False),
        sa.Column('credential_id', sa.String, sa.ForeignKey('agent_credentials.id'), nullable=False),
        sa.Column('device_id', sa.String, nullable=False),
        sa.Column('version', sa.Integer, nullable=False),
        sa.Column('branch', sa.String, nullable=False),
        sa.Column('revision', sa.String, nullable=False),
        sa.Column('sessions', sa.JSON, nullable=False),
        sa.Column('state', sa.String, nullable=False),
        sa.Column('max_handoffs', sa.Integer, nullable=False),
        sa.Column('lease_id', sa.String, unique=True),
        sa.Column('handoff_id', sa.String),
        sa.Column('created_at', sa.String, nullable=False),
        sa.Column('expires_at', sa.String, nullable=False))
    op.create_index('ix_codex_relays_task_id','codex_relays',['task_id'])


def downgrade():
    op.execute("UPDATE task_leases SET active=0 WHERE id IN (SELECT lease_id FROM codex_relays)")
    op.drop_table('codex_relays')
