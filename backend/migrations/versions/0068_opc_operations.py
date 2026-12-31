"""个人空间的派发限制记录和幂等重放计数。"""
from alembic import op
import sqlalchemy as sa

revision = "0068"
down_revision = "0067"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_space_limits",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("space_id", sa.String, sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("owner_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("dispatch_paused", sa.Boolean, nullable=False),
        sa.Column("adjustments_paused", sa.Boolean, nullable=False),
        sa.Column("channel", sa.String, nullable=False),
        sa.Column("fingerprint", sa.String, nullable=False),
        sa.Column("impact", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("space_id", "version", name="uq_opc_space_limit_version"))
    op.create_index("ix_opc_space_limits_space_id", "opc_space_limits", ["space_id"])

    op.create_table("opc_replay_counts",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("operation", sa.String, nullable=False),
        sa.Column("count", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("last_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "operation", name="uq_opc_replay_operation"))
    op.create_index("ix_opc_replay_counts_goal_id", "opc_replay_counts", ["goal_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_space_limits LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_replay_counts LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_replay_counts")
    op.drop_table("opc_space_limits")
