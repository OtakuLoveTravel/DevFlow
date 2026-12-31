"""只追加的个人计划及稳定步骤编号。"""
from alembic import op
import sqlalchemy as sa

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_plans",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("goal_id", sa.String, sa.ForeignKey("opc_goals.id"), nullable=False),
        sa.Column("previous_id", sa.String, sa.ForeignKey("opc_plans.id")),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("snapshot", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("goal_id", "version", name="uq_opc_plan_version"))
    op.create_table("opc_steps",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("plan_id", sa.String, sa.ForeignKey("opc_plans.id"), nullable=False),
        sa.Column("code", sa.String, nullable=False),
        sa.Column("definition", sa.JSON, nullable=False),
        sa.UniqueConstraint("plan_id", "code", name="uq_opc_step_code"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM opc_plans LIMIT 1")):
        raise RuntimeError("已有计划版本，不能丢弃步骤和依赖")
    op.drop_table("opc_steps")
    op.drop_table("opc_plans")
