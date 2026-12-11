"""智能助手建议独立暂存，人工确认才创建任务。"""
from alembic import op
from task_center.integrations.records import AssistantDraft,AssistantDraftOperation
revision='0017'
down_revision='0016'
branch_labels=None
depends_on=None

def upgrade():
    AssistantDraft.__table__.create(op.get_bind(),checkfirst=True)
    AssistantDraftOperation.__table__.create(op.get_bind(),checkfirst=True)

def downgrade():
    AssistantDraftOperation.__table__.drop(op.get_bind(),checkfirst=True)
    AssistantDraft.__table__.drop(op.get_bind(),checkfirst=True)
