"""独立日期推算投入与不可变周报版本。"""
from alembic import op
import sqlalchemy as sa
revision='0012'
down_revision='0011'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('deployments') as batch:
        batch.add_column(sa.Column('project_customer_id',sa.String(),nullable=True))
        batch.create_foreign_key('fk_deployment_project_customer','project_customers',['project_customer_id'],['id'])
    op.execute("UPDATE deployments SET project_customer_id=(SELECT id FROM project_customers WHERE project_customers.project_id=deployments.project_id AND project_customers.customer_id=deployments.customer_id) WHERE (SELECT COUNT(*) FROM project_customers WHERE project_customers.project_id=deployments.project_id AND project_customers.customer_id=deployments.customer_id)=1")
    op.add_column("projects",sa.Column("status",sa.String(),nullable=False,server_default="active"))
    op.add_column("tasks",sa.Column("execution_mode",sa.String(),nullable=False,server_default="standard"))
    op.add_column("deployments",sa.Column("implementation_owner_ids",sa.JSON(),nullable=True,server_default="[]"))
    op.create_table('date_efforts',sa.Column('task_id',sa.String(),sa.ForeignKey('tasks.id'),primary_key=True),sa.Column('basis',sa.String(),nullable=False),sa.Column('start_date',sa.String()),sa.Column('end_date',sa.String()),sa.Column('daily_minutes',sa.Integer(),nullable=False),sa.Column('participants',sa.JSON(),nullable=False),sa.Column('total_minutes',sa.Integer(),nullable=False),sa.Column('status',sa.String(),nullable=False),sa.Column('reason',sa.String(),nullable=False),sa.Column('calculated_at',sa.String(),nullable=False))
    op.add_column('report_snapshots',sa.Column('revision',sa.Integer(),nullable=False,server_default='1'))
    op.add_column('report_snapshots',sa.Column('supersedes_id',sa.String(),nullable=True))

def downgrade():
    raise RuntimeError('历史投入及报告版本请通过已验证备份恢复')
