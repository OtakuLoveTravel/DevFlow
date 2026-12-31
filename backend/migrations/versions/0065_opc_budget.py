"""个人单据的额度修订、调用占用及不可改写的账单。"""
from alembic import op
import sqlalchemy as sa

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_budget_policies",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("settings", sa.JSON, nullable=False),
        sa.Column("actor_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "version", name="uq_opc_budget_revision"))
    op.create_index("ix_opc_budget_policies_goal_id", "opc_budget_policies", ["goal_id"])

    op.create_table("opc_cost_calls",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("reservation_id", sa.String, sa.ForeignKey("opc_reservations.id")),
        sa.Column("planning_id", sa.String, sa.ForeignKey("opc_planning_calls.id")),
        sa.Column("call_key", sa.String, nullable=False),
        sa.Column("source", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("code", sa.String, nullable=False),
        sa.Column("retry", sa.Integer, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("policy_version", sa.Integer, nullable=False),
        sa.Column("currency", sa.String, nullable=False),
        sa.Column("quote_micros", sa.BigInteger),
        sa.Column("seconds", sa.Integer, nullable=False),
        sa.Column("tokens", sa.Integer, nullable=False),
        sa.Column("measured_tokens", sa.BigInteger),
        sa.Column("elapsed", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("closed_at", sa.String),
        sa.UniqueConstraint("goal_id", "call_key", name="uq_opc_cost_call"),
        sa.UniqueConstraint("reservation_id", name="uq_opc_cost_reservation"))
    op.create_index("ix_opc_cost_calls_goal_id", "opc_cost_calls", ["goal_id"])

    op.create_table("opc_cost_records",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("call_id", sa.String, sa.ForeignKey("opc_cost_calls.id"), nullable=False),
        sa.Column("source", sa.String, nullable=False),
        sa.Column("reference", sa.String, nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("micros", sa.BigInteger),
        sa.Column("currency", sa.String, nullable=False),
        sa.Column("reverses", sa.String),
        sa.Column("final", sa.Boolean, nullable=False),
        sa.Column("actor_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("call_id", "source", "reference", name="uq_opc_charge_origin"),
        sa.UniqueConstraint("call_id", "source", "currency", "sequence", name="uq_opc_charge_sequence"),
        sa.UniqueConstraint("call_id", "source", "reverses", name="uq_opc_charge_reversal"))
    op.create_index("ix_opc_cost_records_goal_id", "opc_cost_records", ["goal_id"])
    op.create_index("ix_opc_cost_records_call_id", "opc_cost_records", ["call_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_budget_policies LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_cost_calls LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_cost_records LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_cost_records")
    op.drop_table("opc_cost_calls")
    op.drop_table("opc_budget_policies")
