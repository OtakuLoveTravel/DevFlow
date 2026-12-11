"""实际开始和测试记录独立于计划日期。"""
from alembic import op
import sqlalchemy as sa
revision='0006'
down_revision='0005'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('tasks') as batch:
        batch.add_column(sa.Column('actual_start_at',sa.String(),nullable=True))
        batch.add_column(sa.Column('actual_test_at',sa.String(),nullable=True))
    op.execute("UPDATE tasks SET actual_start_at=(SELECT MIN(created_at) FROM task_events WHERE task_events.task_id=tasks.id AND action='start')")

def downgrade():
    with op.batch_alter_table('tasks') as batch:
        batch.drop_column('actual_test_at');batch.drop_column('actual_start_at')
