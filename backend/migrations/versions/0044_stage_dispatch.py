"""保留原派测轮次。普通关联没有阶段，也不自动加入交接流程。"""
from alembic import op
import sqlalchemy as sa

revision = '0044'
down_revision = '0043'
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column('task_links', 'test_round', new_column_name='source_round')
    op.add_column('task_links', sa.Column('stage', sa.String(), nullable=True))
    op.execute("UPDATE task_links SET stage='test' WHERE source_round IS NOT NULL")


def downgrade():
    # 旧版能保留开发、运维的普通关联，但不能把它们误认成派测。
    op.execute("UPDATE task_links SET source_round=NULL WHERE stage IS NOT 'test'")
    op.drop_column('task_links', 'stage')
    op.alter_column('task_links', 'source_round', new_column_name='test_round')
