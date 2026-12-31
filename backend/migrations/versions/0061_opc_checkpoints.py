"""个人执行端本地成果登记，按本次尝试唯一。"""
from alembic import op
import sqlalchemy as sa

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_checkpoints",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("attempt_id", sa.String, sa.ForeignKey("opc_attempts.id"), nullable=False),
        sa.Column("round", sa.Integer, nullable=False),
        sa.Column("proof", sa.JSON, nullable=False),
        sa.Column("observed_at", sa.String, nullable=False),
        sa.UniqueConstraint("attempt_id", name="uq_opc_checkpoint_attempt"))


def downgrade():
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT 1 FROM opc_checkpoints LIMIT 1")):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_checkpoints")
