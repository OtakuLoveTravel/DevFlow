"""本人待决问题、依赖范围和独立收件记录。"""
from alembic import op
import sqlalchemy as sa

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_decisions",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("fact_digest", sa.String, nullable=False),
        sa.Column("active_key", sa.String),
        sa.Column("context", sa.JSON, nullable=False),
        sa.Column("state", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("closed_at", sa.String),
        sa.UniqueConstraint("goal_id", "active_key", name="uq_opc_decision_open"))
    op.create_index("ix_opc_decisions_goal_id", "opc_decisions", ["goal_id"])

    op.create_table("opc_decision_steps",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("decision_id", sa.String, sa.ForeignKey("opc_decisions.id"), nullable=False),
        sa.Column("step_id", sa.String, sa.ForeignKey("opc_steps.id"), nullable=False),
        sa.Column("impact", sa.String, nullable=False),
        sa.UniqueConstraint("decision_id", "step_id", name="uq_opc_decision_step"))
    op.create_index("ix_opc_decision_steps_decision_id", "opc_decision_steps", ["decision_id"])

    op.create_table("opc_decision_notices",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("decision_id", sa.String, sa.ForeignKey("opc_decisions.id"), nullable=False),
        sa.Column("owner_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("read_at", sa.String),
        sa.UniqueConstraint("decision_id", name="uq_opc_decision_notice"))
    op.create_index("ix_opc_decision_notices_owner_id", "opc_decision_notices", ["owner_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_decisions LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_decision_steps LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_decision_notices LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_decision_notices")
    op.drop_table("opc_decision_steps")
    op.drop_table("opc_decisions")
