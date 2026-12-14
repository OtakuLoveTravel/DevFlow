"""任务AI自主执行确认；历史任务保持未确认，不推断或补造授权。"""
from alembic import op
import sqlalchemy as sa

revision='0018'
down_revision='0017'
branch_labels=None
depends_on=None


def upgrade():
    existing={column['name'] for column in sa.inspect(op.get_bind()).get_columns('tasks')}
    columns=[sa.Column('ai_execution_confirmed',sa.Boolean(),nullable=False,server_default=sa.false()),sa.Column('ai_instructions',sa.Text(),nullable=False,server_default=''),sa.Column('ai_confirmed_by',sa.String(),nullable=True),sa.Column('ai_confirmed_at',sa.String(),nullable=True)]
    for column in columns:
        if column.name not in existing:op.add_column('tasks',column)


def downgrade():
    for name in ('ai_confirmed_at','ai_confirmed_by','ai_instructions','ai_execution_confirmed'):
        op.drop_column('tasks',name)
