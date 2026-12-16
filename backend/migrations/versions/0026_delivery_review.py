"""按交付版本保存执行端审校记录及服务端提示，旧记录不推断审校结果。"""
from alembic import op
import sqlalchemy as sa

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('deliveries', sa.Column('delivery_review', sa.Text()))
    op.add_column('deliveries', sa.Column('delivery_review_hints', sa.JSON(), nullable=False, server_default='[]'))


def downgrade():
    op.drop_column('deliveries', 'delivery_review_hints')
    op.drop_column('deliveries', 'delivery_review')
