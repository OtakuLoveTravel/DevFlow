"""账号性别可留空，旧账号不推断性别。"""
from alembic import op
import sqlalchemy as sa

revision = '0042'
down_revision = '0041'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('gender', sa.String(6), nullable=True))


def downgrade():
    op.drop_column('users', 'gender')
