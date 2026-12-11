"""独立Agent凭证支持显式永久；租约及上传到期不变。"""
from alembic import op
import sqlalchemy as sa
revision='0014'
down_revision='0013'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('agent_credentials') as batch:
        batch.alter_column('expires_at',existing_type=sa.String(),nullable=True)

def downgrade():
    raise RuntimeError('永久令牌不能无损降为有限令牌，请从迁移前备份恢复')
