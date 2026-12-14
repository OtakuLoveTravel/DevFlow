"""独立的来源关联，无需改写已有任务、依赖或附件授权。"""
from alembic import op
import sqlalchemy as sa

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'task_links',
        sa.Column('task_id', sa.String(), sa.ForeignKey('tasks.id'), primary_key=True),
        sa.Column('source_task_id', sa.String(), sa.ForeignKey('tasks.id'), nullable=False),
    )
    op.create_index('ix_task_links_source_task_id', 'task_links', ['source_task_id'])


def downgrade():
    op.drop_table('task_links')
