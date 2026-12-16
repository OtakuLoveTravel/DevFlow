revision = '0036'
down_revision = '0035'
branch_labels = None
depends_on = None


from alembic import op
import sqlalchemy as sa


def upgrade():
    op.create_table('content_revisions',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('project_id', sa.String, nullable=False),
        sa.Column('kind', sa.String, nullable=False),
        sa.Column('stream', sa.String, nullable=False),
        sa.Column('version', sa.Integer, nullable=False),
        sa.Column('actor_id', sa.String, nullable=False),
        sa.Column('created_at', sa.String, nullable=False),
        sa.Column('body', sa.JSON, nullable=False),
        sa.UniqueConstraint('stream', 'version'))
    op.create_table('content_receipts',
        sa.Column('id', sa.String, primary_key=True),
        sa.Column('digest', sa.String, nullable=False),
        sa.Column('result', sa.JSON, nullable=False))


def downgrade():
    op.drop_table('content_receipts')
    op.drop_table('content_revisions')
