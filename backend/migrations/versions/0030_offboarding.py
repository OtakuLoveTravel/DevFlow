"""离职确认请求与脱敏结果。"""
from alembic import op
import sqlalchemy as sa

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'offboarding_receipts',
        sa.Column('actor_id', sa.String, sa.ForeignKey('users.id'), primary_key=True),
        sa.Column('request_id', sa.String, primary_key=True),
        sa.Column('user_id', sa.String, sa.ForeignKey('users.id'), nullable=False),
        sa.Column('digest', sa.String, nullable=False),
        sa.Column('result', sa.JSON, nullable=False),
        sa.Column('created_at', sa.String, nullable=False),
    )


def downgrade():
    op.drop_table('offboarding_receipts')
