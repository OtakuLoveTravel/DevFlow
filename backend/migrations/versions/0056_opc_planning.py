"""老目标固定模板规划，仅新目标采用本人选定的总经理版本。"""
from alembic import op
import sqlalchemy as sa

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("opc_goals", sa.Column("manager_version", sa.Integer, nullable=False, server_default="1"))
    op.create_table("opc_planning_calls",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("actor_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("fingerprint", sa.String, nullable=False),
        sa.Column("consent", sa.Boolean, nullable=False),
        sa.Column("packet", sa.JSON, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("calls", sa.Integer, nullable=False),
        sa.Column("usage", sa.JSON, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.Column("updated_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "fingerprint", "consent", name="uq_opc_planning_scope"))
    op.create_table("opc_planning_gaps",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("fact_digest", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "fact_digest", name="uq_opc_planning_gap"))


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_planning_calls LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_planning_gaps LIMIT 1"))
            or conn.scalar(sa.text("SELECT 1 FROM opc_goals WHERE manager_version<>1 LIMIT 1"))):
        raise RuntimeError("已有个人规划或配置绑定，请先归档")
    op.drop_table("opc_planning_gaps")
    op.drop_table("opc_planning_calls")
    op.drop_column("opc_goals","manager_version")
