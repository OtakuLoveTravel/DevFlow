"""按目标排序的待处理事件与可恢复的最新消费位置。"""
from alembic import op
import sqlalchemy as sa

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_events",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("event_key", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("goal_version", sa.Integer, nullable=False),
        sa.Column("grant_version", sa.Integer, nullable=False),
        sa.Column("due_at", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("processed_at", sa.String),
        sa.Column("result", sa.String),
        sa.UniqueConstraint("goal_id", "event_key", name="uq_opc_event_key"),
        sa.UniqueConstraint("goal_id", "sequence", name="uq_opc_sequence"))
    op.create_index("ix_opc_events_due_at", "opc_events", ["due_at"])

    op.create_table("opc_cursors",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("sequence", sa.Integer, nullable=False),
        sa.Column("state", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("ready", sa.JSON, nullable=False),
        sa.Column("proof", sa.JSON, nullable=False),
        sa.Column("checked_at", sa.String, nullable=False),
        sa.Column("next_at", sa.String),
        sa.UniqueConstraint("goal_id", name="uq_opc_cursor"))
    op.create_index("ix_opc_cursors_next_at", "opc_cursors", ["next_at"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_events LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_cursors LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_cursors")
    op.drop_table("opc_events")
