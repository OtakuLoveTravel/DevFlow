"""本人客户端设备及一次性定向执行请求。"""
from alembic import op
import sqlalchemy as sa

revision = '0028'
down_revision = '0027'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('agent_devices',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('credential_id', sa.String, sa.ForeignKey('agent_credentials.id'), nullable=False, unique=True),
        sa.Column('key_hash', sa.String, nullable=False),
        sa.Column('name', sa.String, nullable=False),
        sa.Column('client', sa.String, nullable=False),
        sa.Column('version', sa.String, nullable=False),
        sa.Column('capabilities', sa.JSON, nullable=False),
        sa.Column('enabled', sa.Boolean, nullable=False),
        sa.Column('paused', sa.Boolean, nullable=False),
        sa.Column('mode', sa.String, nullable=False),
        sa.Column('last_seen_at', sa.String, nullable=False))
    op.create_table('agent_run_requests',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('user_id', sa.String, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('task_id', sa.String, sa.ForeignKey('tasks.id'), nullable=False),
        sa.Column('device_id', sa.String, sa.ForeignKey('agent_devices.id'), nullable=False),
        sa.Column('request_id', sa.String, nullable=False),
        sa.Column('expected_version', sa.Integer, nullable=False),
        sa.Column('status', sa.String, nullable=False),
        sa.Column('reason', sa.String, nullable=False),
        sa.Column('created_at', sa.String, nullable=False),
        sa.Column('expires_at', sa.String, nullable=False),
        sa.UniqueConstraint('user_id', 'request_id'))
    op.create_index('uq_agent_run_reserved', 'agent_run_requests', ['task_id'], unique=True,
                    sqlite_where=sa.text("status IN ('pending','failed')"))
    op.create_index('ix_agent_run_user', 'agent_run_requests', ['user_id', 'created_at'])


def downgrade():
    op.drop_table('agent_run_requests')
    op.drop_table('agent_devices')
