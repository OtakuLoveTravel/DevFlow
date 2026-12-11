"""项目仓库、客户分支、个人目录、无邮箱账号及导入档案。"""
from alembic import op
import sqlalchemy as sa
revision='0008'
down_revision='0007'
branch_labels=None
depends_on=None

def upgrade():
    with op.batch_alter_table('users') as batch:
        batch.alter_column('email',existing_type=sa.String(),nullable=True)
        batch.add_column(sa.Column('username',sa.String(),nullable=True))
        batch.add_column(sa.Column('must_change_password',sa.Boolean(),nullable=True))
        batch.create_unique_constraint('uq_users_username',['username'])
    op.execute('UPDATE users SET username=email, must_change_password=0')
    op.add_column('projects',sa.Column('git_url',sa.Text(),nullable=True))
    op.execute("UPDATE projects SET git_url=''")
    op.add_column('email_verifications',sa.Column('target_email',sa.String(),nullable=True))
    op.create_table('customers',sa.Column('id',sa.String(),primary_key=True),sa.Column('name',sa.String(),nullable=False,unique=True),sa.Column('description',sa.Text()))
    op.create_table('project_customers',sa.Column('id',sa.String(),primary_key=True),sa.Column('project_id',sa.String(),sa.ForeignKey('projects.id'),nullable=False),sa.Column('customer_id',sa.String(),sa.ForeignKey('customers.id'),nullable=False),sa.Column('git_branch',sa.String()),sa.UniqueConstraint('project_id','customer_id'))
    op.create_table('user_workspaces',sa.Column('id',sa.String(),primary_key=True),sa.Column('user_id',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('project_id',sa.String(),sa.ForeignKey('projects.id'),nullable=False),sa.Column('customer_id',sa.String(),sa.ForeignKey('customers.id'),nullable=True),sa.Column('customer_key',sa.String(),nullable=False),sa.Column('local_directory',sa.Text(),nullable=False),sa.UniqueConstraint('user_id','project_id','customer_key'))
    op.create_table('import_batches',sa.Column('id',sa.String(),primary_key=True),sa.Column('source_name',sa.String(),nullable=False),sa.Column('source_sha256',sa.String(),unique=True,nullable=False),sa.Column('source_url',sa.Text()),sa.Column('source_storage_key',sa.String(),nullable=False),sa.Column('status',sa.String()),sa.Column('summary',sa.JSON()),sa.Column('created_by',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('created_at',sa.String()))
    with op.batch_alter_table('tasks') as batch:
        batch.add_column(sa.Column('customer_id',sa.String(),nullable=True))
        batch.add_column(sa.Column('source_status',sa.Text(),nullable=True))
        batch.add_column(sa.Column('source_batch_id',sa.String(),nullable=True))
        batch.add_column(sa.Column('source_row',sa.Integer(),nullable=True))
        batch.create_foreign_key('fk_task_customer','customers',['customer_id'],['id'])
        batch.create_foreign_key('fk_task_import_batch','import_batches',['source_batch_id'],['id'])
    op.execute("UPDATE tasks SET source_status=''")
    op.create_table('import_rows',sa.Column('id',sa.String(),primary_key=True),sa.Column('batch_id',sa.String(),sa.ForeignKey('import_batches.id'),nullable=False),sa.Column('row_number',sa.Integer(),nullable=False),sa.Column('sheet_name',sa.String(),nullable=False),sa.Column('raw',sa.JSON()),sa.Column('task_id',sa.String(),sa.ForeignKey('tasks.id'),nullable=True),sa.Column('warnings',sa.JSON()),sa.UniqueConstraint('batch_id','sheet_name','row_number'))

def downgrade():
    raise RuntimeError('真实数据迁入关系不能无损回退，请恢复升级前完整数据卷备份')
