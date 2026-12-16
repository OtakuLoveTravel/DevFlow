"""仅本人明确选择的 Codex 配对跟随项目权限变化。"""
from alembic import op
import sqlalchemy as sa

revision = '0038'
down_revision = '0037'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('agent_credentials', sa.Column('all_projects', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('agent_credentials', 'all_projects')
