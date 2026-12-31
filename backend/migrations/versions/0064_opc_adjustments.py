"""按原授权记录受限调整和拒绝理由。"""
from alembic import op
import sqlalchemy as sa

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_adjustments",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("event_key", sa.String, nullable=False),
        sa.Column("grant_id", sa.String, sa.ForeignKey("opc_grants.id")),
        sa.Column("before_id", sa.String, sa.ForeignKey("opc_plans.id")),
        sa.Column("after_id", sa.String, sa.ForeignKey("opc_plans.id")),
        sa.Column("source", sa.String, nullable=False),
        sa.Column("outcome", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("details", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "event_key", name="uq_opc_adjustment_event"))
    op.create_index("ix_opc_adjustments_goal_id", "opc_adjustments", ["goal_id"])
    op.create_index("ix_opc_adjustments_grant_id", "opc_adjustments", ["grant_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_adjustments LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_adjustments")
