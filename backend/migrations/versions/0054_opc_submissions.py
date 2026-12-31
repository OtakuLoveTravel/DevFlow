"""每份清单只关联一份原任务交付。"""
from alembic import op
import sqlalchemy as sa

revision = "0054"
down_revision = "0053"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_submissions",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("attempt_id", sa.String, sa.ForeignKey("opc_attempts.id"), unique=True, nullable=False),
        sa.Column("delivery_id", sa.String, sa.ForeignKey("deliveries.id"), unique=True, nullable=False),
        sa.Column("delivery_version", sa.Integer, nullable=False),
        sa.Column("round", sa.Integer, nullable=False),
        sa.Column("fingerprint", sa.String, nullable=False),
        sa.Column("snapshot", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("decision", sa.String),sa.Column("criteria",sa.JSON),
        sa.Column("opinion",sa.Text),sa.Column("decided_at",sa.String),
        sa.UniqueConstraint("goal_id", "round", name="uq_opc_submission_round"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM opc_submissions LIMIT 1")):
        raise RuntimeError("请保留已有交付和终验记录")
    op.drop_table("opc_submissions")
