"""普通关联不变，派发的测试工单额外记录来源单的验收轮次。"""
from alembic import op
import sqlalchemy as sa

revision = '0041'
down_revision = '0040'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('task_links', sa.Column('test_round', sa.String, nullable=True))


def downgrade():
    op.drop_column('task_links', 'test_round')
