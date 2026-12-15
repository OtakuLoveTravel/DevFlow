"""历史任务只继承有明确身份的本人确认。"""
from alembic import op
import sqlalchemy as sa

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tasks', sa.Column('ai_confirmations', sa.JSON(), nullable=False, server_default='{}'))
    op.execute("""UPDATE tasks SET ai_confirmations = json_object(ai_confirmed_by,
        json_object('at',ai_confirmed_at,'instructions',ai_instructions))
        WHERE ai_execution_confirmed=1 AND length(trim(ai_confirmed_by))>0
        AND length(trim(ai_confirmed_at))>0 AND length(trim(ai_instructions))>0""")
    op.execute("""UPDATE task_leases SET active=0 WHERE active=1 AND NOT EXISTS (
        SELECT 1 FROM tasks t, json_each(t.ai_confirmations) a
        WHERE t.id=task_leases.task_id AND a.key=task_leases.assignee_id)""")


def downgrade():
    # 旧版本只支持全员共用的开关，不能把个人许可扩大到其他人。
    op.execute('UPDATE task_leases SET active=0 WHERE active=1')
    op.execute('UPDATE tasks SET ai_execution_confirmed=0, ai_confirmed_by=NULL, ai_confirmed_at=NULL')
    op.drop_column('tasks','ai_confirmations')
