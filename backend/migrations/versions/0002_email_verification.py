"""增加收件邮箱实际验证记录。"""
from alembic import op
import sqlalchemy as sa
revision='0002'
down_revision='0001'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('email_verifications',sa.Column('id',sa.String(),primary_key=True),sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('token_hash',sa.String(),unique=True),sa.Column('expires_at',sa.String()))

def downgrade():
    op.drop_table('email_verifications')
