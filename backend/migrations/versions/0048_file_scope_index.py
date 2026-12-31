"""按文件校验关联范围时只检索该文件的任务，保留原有唯一约束。"""
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_task_files_file_task", "task_files", ["file_id", "task_id"])


def downgrade():
    op.drop_index("ix_task_files_file_task", table_name="task_files")
