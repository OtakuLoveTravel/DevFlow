"""任务多负责人；原任务默认保留创建人为负责人。"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from alembic import op
import sqlalchemy as sa
revision='0009'
down_revision='0008'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('tasks',sa.Column('completed_at',sa.String(),nullable=True))
    connection=op.get_bind()
    for task in connection.execute(sa.text("SELECT id,fields FROM tasks WHERE status='accepted'")).mappings():
        try:
            fields=json.loads(task['fields']) if isinstance(task['fields'],str) else task['fields']
            value=fields.get('source',{}).get('raw',{}).get('values',{}).get('实际交付日期')
            if not isinstance(value,str) or not value.strip():continue
            parsed=datetime.fromisoformat(value.strip().replace('Z','+00:00'))
            if parsed.tzinfo is None:parsed=parsed.replace(tzinfo=ZoneInfo('Asia/Shanghai'))
            connection.execute(sa.text('UPDATE tasks SET completed_at=:completed WHERE id=:id'),{'completed':parsed.isoformat(),'id':task['id']})
        except (ValueError,TypeError,AttributeError):
            continue
    op.create_table('task_owners',sa.Column('id',sa.String(),primary_key=True),sa.Column('task_id',sa.String(),sa.ForeignKey('tasks.id'),nullable=False),sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.UniqueConstraint('task_id','user_id'))
    op.execute("INSERT INTO task_owners (id,task_id,user_id) SELECT lower(hex(randomblob(16))),id,created_by FROM tasks")


def downgrade():
    op.drop_table('task_owners')
    op.drop_column('tasks','completed_at')
