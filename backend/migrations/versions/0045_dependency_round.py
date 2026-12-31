"""普通前置默认按直接状态判断。仅显式选择的关系保存验收轮次。"""
from alembic import op
import sqlalchemy as sa

revision = '0045'
down_revision = '0044'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('task_dependencies', sa.Column('source_round', sa.String(), nullable=True))


def downgrade():
    op.drop_column('task_dependencies', 'source_round')
