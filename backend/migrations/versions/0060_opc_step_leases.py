"""复用主任务写租约，保存尝试绑定和迟到记录。"""
from alembic import op
import sqlalchemy as sa

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_step_leases",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("reservation_id", sa.String, sa.ForeignKey("opc_reservations.id"), nullable=False),
        sa.Column("attempt_id", sa.String, sa.ForeignKey("opc_attempts.id"), nullable=False),
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.id"), nullable=False),
        sa.Column("lease_id", sa.String, sa.ForeignKey("task_leases.id"), nullable=False),
        sa.Column("credential_id", sa.String, sa.ForeignKey("agent_credentials.id"), nullable=False),
        sa.Column("device_id", sa.String, sa.ForeignKey("agent_devices.id"), nullable=False),
        sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("lease_version", sa.Integer, nullable=False),
        sa.Column("grant_version", sa.Integer, nullable=False),
        sa.Column("goal_version", sa.Integer, nullable=False),
        sa.Column("task_version", sa.Integer, nullable=False),
        sa.Column("plan_version", sa.Integer, nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("input_digest", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("expires_at", sa.String, nullable=False),
        sa.Column("timeout_at", sa.String, nullable=False),
        sa.Column("receipt", sa.JSON),
        sa.Column("stopped_at", sa.String),
        sa.Column("stop", sa.JSON),
        sa.UniqueConstraint("reservation_id", name="uq_opc_lease_reservation"),
        sa.UniqueConstraint("attempt_id", name="uq_opc_lease_attempt"),
        sa.UniqueConstraint("task_id", "epoch", name="uq_opc_lease_epoch"))
    op.create_index("ix_opc_step_leases_task_id", "opc_step_leases", ["task_id"])
    op.create_index("ix_opc_step_leases_status", "opc_step_leases", ["status"])

    op.create_table("opc_step_denials",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("execution_id", sa.String, sa.ForeignKey("opc_step_leases.id"), nullable=False),
        sa.Column("operation", sa.String, nullable=False),
        sa.Column("request_digest", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("execution_id", "operation", "request_digest", name="uq_opc_denial"))
    op.create_index("ix_opc_step_denials_execution_id", "opc_step_denials", ["execution_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_step_leases LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_step_denials LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_step_denials")
    op.drop_table("opc_step_leases")
