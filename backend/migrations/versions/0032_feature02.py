"""个人速记、每日排序和幂等回执。"""
from alembic import op
import sqlalchemy as sa

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('personal_notes',
        sa.Column('id',sa.String,primary_key=True),
        sa.Column('user_id',sa.String,sa.ForeignKey('users.id'),nullable=False),
        sa.Column('text',sa.Text,nullable=False),
        sa.Column('day',sa.String,nullable=False),
        sa.Column('remind_at',sa.String),
        sa.Column('waiting',sa.String,nullable=False),
        sa.Column('completed',sa.String),
        sa.Column('converted',sa.String),
        sa.Column('version',sa.Integer,nullable=False))
    op.create_table('personal_plans',
        sa.Column('user_id',sa.String,sa.ForeignKey('users.id'),primary_key=True),
        sa.Column('version',sa.Integer,nullable=False),
        sa.Column('days',sa.JSON,nullable=False),
        sa.Column('overrides',sa.JSON,nullable=False),
        sa.Column('purpose',sa.String))
    op.create_table('personal_requests',
        sa.Column('id',sa.String,primary_key=True),
        sa.Column('digest',sa.String,nullable=False),
        sa.Column('result',sa.JSON,nullable=False))


def downgrade():
    for table in ('personal_requests','personal_plans','personal_notes'):
        op.drop_table(table)
