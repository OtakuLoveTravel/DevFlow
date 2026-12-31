"""接收项目不保存原目标、材料或个人标识。"""
from alembic import op
import sqlalchemy as sa

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_transfers",
        sa.Column("id",sa.String,primary_key=True),
        sa.Column("goal_id",sa.String,sa.ForeignKey("opc_goals.id"),nullable=False),
        sa.Column("goal_version",sa.Integer,nullable=False),
        sa.Column("version",sa.Integer,nullable=False),
        sa.Column("status",sa.String,nullable=False),
        sa.Column("packet",sa.JSON,nullable=False),
        sa.Column("fingerprint",sa.String,nullable=False),
        sa.Column("draft_number",sa.String,unique=True),
        sa.Column("operator_id",sa.String,sa.ForeignKey("users.id"),nullable=False),
        sa.Column("created_at",sa.String,nullable=False),
        sa.Column("decided_at",sa.String))
    op.create_index("ix_opc_transfers_goal_id","opc_transfers",["goal_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM opc_transfers LIMIT 1")):
        raise RuntimeError("已有个人移交记录，请先归档")
    op.drop_table("opc_transfers")
