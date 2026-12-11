"""显式交付要求、完整计划历史与职责推荐审计。"""
from alembic import op
import sqlalchemy as sa
revision='0005'
down_revision='0004'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('assignee_recommendations',sa.Column('id',sa.String(),primary_key=True),sa.Column('actor_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('project_id',sa.String(),sa.ForeignKey('projects.id'),nullable=False),sa.Column('inputs',sa.JSON()),sa.Column('candidates',sa.JSON()),sa.Column('created_at',sa.String()))
    with op.batch_alter_table('tasks') as batch:
        batch.add_column(sa.Column('deliverable',sa.Text(),nullable=True))
        batch.add_column(sa.Column('recommendation_id',sa.String(),nullable=True))
        batch.create_foreign_key('fk_task_recommendation','assignee_recommendations',['recommendation_id'],['id'])
    with op.batch_alter_table('task_plan_versions') as batch:
        batch.add_column(sa.Column('test_date',sa.String(),nullable=True))
        batch.add_column(sa.Column('review_date',sa.String(),nullable=True))
        batch.add_column(sa.Column('release_date',sa.String(),nullable=True))
    op.execute("UPDATE tasks SET deliverable='历史工单未单独填写交付物，请按既有验收标准核对' WHERE status != 'draft' AND deliverable IS NULL")
    op.execute("UPDATE tasks SET deliverable='' WHERE deliverable IS NULL")

def downgrade():
    with op.batch_alter_table('task_plan_versions') as batch:
        batch.drop_column('release_date');batch.drop_column('review_date');batch.drop_column('test_date')
    with op.batch_alter_table('tasks') as batch:
        batch.drop_constraint('fk_task_recommendation',type_='foreignkey');batch.drop_column('recommendation_id');batch.drop_column('deliverable')
    op.drop_table('assignee_recommendations')
