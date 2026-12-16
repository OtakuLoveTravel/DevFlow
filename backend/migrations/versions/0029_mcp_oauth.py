"""远程 MCP 的授权码摘要、受众与本人授权范围。"""
from alembic import op
import sqlalchemy as sa

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'mcp_oauth_grants',
        sa.Column('code_hash', sa.String, primary_key=True),
        sa.Column('client_id', sa.String, nullable=False),
        sa.Column('redirect_uri', sa.String, nullable=False),
        sa.Column('resource', sa.String, nullable=False),
        sa.Column('challenge', sa.String, nullable=False),
        sa.Column('user_id', sa.String, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('session_hash', sa.String, nullable=False),
        sa.Column('scopes', sa.JSON, nullable=False),
        sa.Column('projects', sa.JSON, nullable=False),
        sa.Column('expires_at', sa.String, nullable=False),
        sa.Column('credential_id', sa.String, sa.ForeignKey('agent_credentials.id'), unique=True),
    )


def downgrade():
    # Never let a pre-OAuth backend accept these credentials as unrestricted API tokens.
    op.execute("UPDATE agent_credentials SET active=0 WHERE id IN (SELECT credential_id FROM mcp_oauth_grants)")
    op.drop_table('mcp_oauth_grants')
