"""助手会话可选客户；保留旧会话、消息和运行记录。"""
from alembic import op
import sqlalchemy as sa
revision='0016'
down_revision='0015'
branch_labels=None
depends_on=None

def upgrade():
    if 'customer_id' not in {column['name'] for column in sa.inspect(op.get_bind()).get_columns('conversations')}:
        op.execute('ALTER TABLE conversations ADD COLUMN customer_id VARCHAR REFERENCES customers(id)')

def downgrade():
    if 'customer_id' in {column['name'] for column in sa.inspect(op.get_bind()).get_columns('conversations')}:
        op.execute('ALTER TABLE conversations DROP COLUMN customer_id')
