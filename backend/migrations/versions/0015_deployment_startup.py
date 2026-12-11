"""实施档案独立启动说明，旧记录保持空值。"""
from alembic import op
import sqlalchemy as sa
revision='0015'
down_revision='0014'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('deployments',sa.Column('startup_instructions',sa.Text(),nullable=True,server_default=''))

def downgrade():
    op.drop_column('deployments','startup_instructions')
