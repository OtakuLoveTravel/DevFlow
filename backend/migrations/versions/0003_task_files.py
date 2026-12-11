"""来源与模板可关联多张工单并按任务分享。"""
from alembic import op
import sqlalchemy as sa
revision='0003'
down_revision='0002'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('task_files',sa.Column('id',sa.String(),primary_key=True),sa.Column('task_id',sa.String(),sa.ForeignKey('tasks.id'),nullable=False),sa.Column('file_id',sa.String(),sa.ForeignKey('files.id'),nullable=False),sa.Column('shared',sa.Boolean()),sa.UniqueConstraint('task_id','file_id'))

def downgrade():op.drop_table('task_files')
