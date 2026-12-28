"""本人补录与经过验收的任务分开标记，历史数据不推断来源。"""
from alembic import op
import sqlalchemy as sa

revision = '0043'
down_revision = '0042'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('recorded_by_self', sa.Boolean(), nullable=False, server_default='0'))


def downgrade():
    op.drop_column('tasks', 'recorded_by_self')
