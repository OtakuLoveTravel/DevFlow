"""个人决策答复与执行范围的原始回执。"""
from alembic import op
import sqlalchemy as sa

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("opc_answers",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("decision_id", sa.String, sa.ForeignKey("opc_decisions.id"), nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("actor_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("option", sa.String, nullable=False),
        sa.Column("preview", sa.JSON, nullable=False),
        sa.Column("reply", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
        sa.UniqueConstraint("decision_id", "revision", name="uq_opc_answer_version"))
    op.create_index("ix_opc_answers_decision_id", "opc_answers", ["decision_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT 1 FROM opc_answers LIMIT 1"))):
        raise RuntimeError("已有个人业务记录，请先归档")
    op.drop_table("opc_answers")
