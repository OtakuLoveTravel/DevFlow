"""隔离步骤执行和产物，保留退回后的每次尝试。"""
from alembic import op
import sqlalchemy as sa

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_attempts",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("code", sa.String, nullable=False),
        sa.Column("generation", sa.Integer, nullable=False),
        sa.Column("mode", sa.String, nullable=False),
        sa.Column("state", sa.String, nullable=False),
        sa.Column("inputs", sa.JSON, nullable=False),
        sa.Column("input_digest", sa.String, nullable=False),
        sa.Column("result", sa.JSON, nullable=False),
        sa.Column("opinion", sa.String, nullable=False),
        sa.Column("started_at", sa.String, nullable=False),
        sa.Column("updated_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "code", "generation", name="uq_opc_attempt"))
    op.create_table("opc_outputs",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("attempt_id", sa.String, sa.ForeignKey("opc_attempts.id"), nullable=False),
        sa.Column("file_id", sa.String, sa.ForeignKey("files.id"), unique=True, nullable=False),
        sa.Column("customer_id", sa.String, sa.ForeignKey("opc_customers.id"), nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("filename", sa.String, nullable=False),
        sa.Column("sha256", sa.String, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("attempt_id", "kind", name="uq_opc_output"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM opc_attempts LIMIT 1")):
        raise RuntimeError("已有运行历史，不能丢弃尝试和产物")
    op.drop_table("opc_outputs")
    op.drop_table("opc_attempts")
