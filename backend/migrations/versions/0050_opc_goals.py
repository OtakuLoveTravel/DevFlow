"""一人空间的材料快照和唯一来源主单。"""
from alembic import op
import sqlalchemy as sa

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_materials",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("space_id", sa.String, sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("customer_id", sa.String, sa.ForeignKey("opc_customers.id"), nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("sha256", sa.String, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("space_id", "customer_id", "name", "version", name="uq_material_version"))
    op.create_table("opc_goals",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("space_id", sa.String, sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("owner_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("customer_id", sa.String, sa.ForeignKey("opc_customers.id"), nullable=False),
        sa.Column("task_id", sa.String, sa.ForeignKey("tasks.id"), unique=True, nullable=False),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("due_at", sa.String, nullable=False),
        sa.Column("criteria", sa.JSON, nullable=False),
        sa.Column("materials", sa.JSON, nullable=False),
        sa.Column("channel", sa.String, nullable=False),
        sa.Column("source_id", sa.String, nullable=False),
        sa.Column("source_digest", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("space_id", "channel", "source_id", name="uq_goal_source"))


def downgrade():
    for table in ("opc_goals", "opc_materials"):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError("请先归档和核对个人目标及材料，不能丢弃数据")
    op.drop_table("opc_goals")
    op.drop_table("opc_materials")
