"""内置助手执行回填工具的持久化幂等记录。"""
from alembic import op
import sqlalchemy as sa
revision='0004'
down_revision='0003'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('assistant_tool_operations',sa.Column('id',sa.String(),primary_key=True),sa.Column('source_key',sa.String(),unique=True,nullable=False),sa.Column('actor_id',sa.String(),nullable=False),sa.Column('tool',sa.String(),nullable=False),sa.Column('args_hash',sa.String(),nullable=False),sa.Column('result',sa.JSON(),nullable=False),sa.Column('created_at',sa.String(),nullable=False))
    op.create_index('ix_assistant_tool_operations_actor_id','assistant_tool_operations',['actor_id'])

def downgrade():
    op.drop_index('ix_assistant_tool_operations_actor_id',table_name='assistant_tool_operations')
    op.drop_table('assistant_tool_operations')
