"""只为个人任务标识建局部索引，核对仅由历史交付版本关联的附件。"""
from alembic import op
import sqlalchemy as sa

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_opc_private_task_ids", "tasks", ["id"], sqlite_where=sa.text(
        "substr(project_id,1,6)='opc:p:' OR substr(owner_team_id,1,6)='opc:t:' "
        "OR substr(customer_id,1,6)='opc:c:'"))


def downgrade():
    op.drop_index("ix_opc_private_task_ids", table_name="tasks")
