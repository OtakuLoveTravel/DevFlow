"""用户可选语言，存量账号沿用浏览器偏好。"""
from alembic import op
import sqlalchemy as sa

revision = '0024'
down_revision = '0023'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('locale', sa.String(5), nullable=True))


def downgrade():
    op.drop_column('users', 'locale')
