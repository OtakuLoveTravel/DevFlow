"""同一目标的返工范围、复核意见与输入版本。"""
from alembic import op
import sqlalchemy as sa

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_reworks",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("grant_id", sa.String, sa.ForeignKey("opc_grants.id")),
        sa.Column("trigger_key", sa.String, nullable=False),
        sa.Column("auto_slot", sa.String),
        sa.Column("mode", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("snapshot", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "trigger_key", name="uq_opc_rework_trigger"),
        sa.UniqueConstraint("auto_slot", name="uq_opc_quality_round"))
    op.create_index("ix_opc_reworks_goal_id", "opc_reworks", ["goal_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_reworks LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_reworks")
