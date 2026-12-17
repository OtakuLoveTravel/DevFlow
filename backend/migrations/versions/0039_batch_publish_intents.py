"""支持 MCP 草稿批量发布的短时本人确认票据。"""
from alembic import op
import sqlalchemy as sa

revision = '0039'
down_revision = '0038'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('batch_publish_intents',
        sa.Column('digest', sa.String, primary_key=True),
        sa.Column('request_hash', sa.String, nullable=False),
        sa.Column('params_hash', sa.String, nullable=False),
        sa.Column('credential_id', sa.String, sa.ForeignKey('agent_credentials.id'), nullable=False),
        sa.Column('user_id', sa.String, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('tasks', sa.JSON, nullable=False),
        sa.Column('expires_at', sa.String, nullable=False),
        sa.Column('consumed_at', sa.String),
        sa.Column('published_count', sa.Integer),
        sa.UniqueConstraint('credential_id', 'request_hash'))


def downgrade():
    op.drop_table('batch_publish_intents')
