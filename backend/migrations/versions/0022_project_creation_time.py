"""新项目记录创建时刻，旧项目没有可靠的时间来源，保留空值。"""
from alembic import op
import sqlalchemy as sa


revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('projects', sa.Column('created_at', sa.String(), nullable=True))


def downgrade():
    op.drop_column('projects', 'created_at')
