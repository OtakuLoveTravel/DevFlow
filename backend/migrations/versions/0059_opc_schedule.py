"""个人预约和等候原因，两项唯一索引只占用未释放的槽位。"""
from alembic import op
import sqlalchemy as sa

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_reservations",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.id"), nullable=False),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("grant_id", sa.String, sa.ForeignKey("opc_grants.id"), nullable=False),
        sa.Column("device_id", sa.String, sa.ForeignKey("agent_devices.id"), nullable=False),
        sa.Column("slot_goal", sa.String),
        sa.Column("slot_device", sa.String),
        sa.Column("attempt_id", sa.String, sa.ForeignKey("opc_attempts.id")),
        sa.Column("code", sa.String, nullable=False),
        sa.Column("input_digest", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("retry_index", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("started_at", sa.String),
        sa.Column("ended_at", sa.String),
        sa.Column("failure", sa.String),
        sa.Column("retry_at", sa.String),
        sa.Column("elapsed", sa.Integer, nullable=False),
        sa.Column("goal_version", sa.Integer, nullable=False),
        sa.Column("task_version", sa.Integer, nullable=False),
        sa.UniqueConstraint("goal_id", "ordinal", name="uq_opc_reservation_order"),
        sa.UniqueConstraint("slot_goal", name="uq_opc_slot_goal"),
        sa.UniqueConstraint("slot_device", name="uq_opc_slot_device"),
        sa.UniqueConstraint("attempt_id", name="uq_opc_run_attempt"))
    op.create_index("ix_opc_reservations_goal_id", "opc_reservations", ["goal_id"])

    op.create_table("opc_queue",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("pinned", sa.Boolean, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("waiting_since", sa.String, nullable=False),
        sa.Column("next_at", sa.String),
        sa.UniqueConstraint("goal_id", name="uq_opc_queue"))


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_reservations LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_queue LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_queue")
    op.drop_table("opc_reservations")
