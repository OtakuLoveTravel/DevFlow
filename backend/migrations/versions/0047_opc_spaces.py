"""个人空间、试点资格、客户显示名和请求回执。保留全部历史项目的原归属。"""
from alembic import op
import sqlalchemy as sa

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade():
    if not op.get_context().as_sql:
        conn = op.get_bind()
        for table, prefix in (("projects", "opc:p:"), ("teams", "opc:t:"), ("customers", "opc:c:")):
            if conn.scalar(sa.text(f"SELECT 1 FROM {table} WHERE substr(id,1,6)=:prefix LIMIT 1"),
                           {"prefix": prefix}):
                raise RuntimeError("旧库标识与个人空间预留范围冲突，请先核对历史记录")
    op.create_table("opc_pilots",
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("changed_by", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("changed_at", sa.String(), nullable=False))
    op.create_table("opc_spaces",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner_id", sa.String(), sa.ForeignKey("users.id"), unique=True, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("timezone", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id"), unique=True, nullable=False),
        sa.Column("team_id", sa.String(), sa.ForeignKey("teams.id"), unique=True, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("archived_at", sa.String()),
        sa.CheckConstraint("status IN ('active','archived')", name="ck_opc_space_status"),
        sa.CheckConstraint("project_id = 'opc:p:' || id", name="ck_opc_space_project"),
        sa.CheckConstraint("team_id = 'opc:t:' || id", name="ck_opc_space_team"))
    op.create_table("opc_customers",
        sa.Column("id", sa.String(), sa.ForeignKey("customers.id"), primary_key=True),
        sa.Column("space_id", sa.String(), sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.CheckConstraint("substr(id,1,length(space_id)+7) = 'opc:c:' || space_id || ':'",
                           name="ck_opc_customer_space"))
    op.create_index("ix_opc_customers_space_id", "opc_customers", ["space_id"])
    op.create_table("opc_receipts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("actor_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("space_id", sa.String(), sa.ForeignKey("opc_spaces.id"), nullable=False),
        sa.Column("result_id", sa.String(), nullable=False),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.UniqueConstraint("actor_id", "operation", "request_id", name="uq_opc_request"))


def downgrade():
    if op.get_context().as_sql:
        raise RuntimeError("请在线检查个人空间是否为空后再回退")
    conn = op.get_bind()
    if any(conn.scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1"))
           for table in ("opc_spaces", "opc_receipts", "opc_customers", "opc_pilots")):
        raise RuntimeError("已有试点或个人空间记录。请关闭入口并恢复经过验证的升级前备份")
    for table in ("opc_receipts", "opc_customers", "opc_spaces", "opc_pilots"):
        op.drop_table(table)
