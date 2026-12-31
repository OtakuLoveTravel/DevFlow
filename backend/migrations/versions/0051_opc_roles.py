"""四个岗位在空间内独立版本化，不增加员工或设备。"""
from alembic import op
import sqlalchemy as sa

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_role_revisions",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("space_id", sa.String, sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("role", sa.String, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("config", sa.JSON, nullable=False),
        sa.Column("created_by", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("space_id", "role", "version", name="uq_opc_role_revision"))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM opc_role_revisions LIMIT 1")):
        raise RuntimeError("请保留已使用的岗位版本")
    op.drop_table("opc_role_revisions")
