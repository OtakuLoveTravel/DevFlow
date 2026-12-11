"""普通草稿共享人工字段保护，无需虚构会话。"""
from alembic import op
import sqlalchemy as sa
revision='0007'
down_revision='0006'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('drafts') as batch:
        batch.alter_column('conversation_id',existing_type=sa.String(),nullable=True)

def downgrade():
    if op.get_bind().execute(sa.text('SELECT COUNT(*) FROM drafts WHERE conversation_id IS NULL')).scalar():
        raise RuntimeError('存在独立草稿保护记录，不能无损回退；请使用升级前备份恢复')
    with op.batch_alter_table('drafts') as batch:
        batch.alter_column('conversation_id',existing_type=sa.String(),nullable=False)
