"""可选实际工时区间；旧日期分钟记录保持原样。"""
from alembic import op
import sqlalchemy as sa
revision='0013'
down_revision='0012'
branch_labels=None
depends_on=None

def upgrade():
    op.add_column('work_logs',sa.Column('started_at',sa.String(),nullable=True))
    op.add_column('work_logs',sa.Column('ended_at',sa.String(),nullable=True))

def downgrade():
    op.drop_column('work_logs','ended_at')
    op.drop_column('work_logs','started_at')
