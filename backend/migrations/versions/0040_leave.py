"""沿用成员请假记录，给旧记录补全类型和初始版本。"""
from alembic import op
import sqlalchemy as sa

revision = '0040'
down_revision = '0039'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('availability_periods', sa.Column('kind', sa.String, nullable=False, server_default='leave'))
    op.add_column('availability_periods', sa.Column('version', sa.Integer, nullable=False, server_default='1'))
    op.create_index('ix_availability_user_dates', 'availability_periods', ['user_id', 'end_date', 'start_date'])


def downgrade():
    op.drop_index('ix_availability_user_dates', table_name='availability_periods')
    op.drop_column('availability_periods', 'version')
    op.drop_column('availability_periods', 'kind')
