"""部署档案和加密凭据。"""
from alembic import op
import sqlalchemy as sa
revision='0011'
down_revision='0010'
branch_labels=None
depends_on=None

def upgrade():
    columns=[sa.Column('id',sa.String(),primary_key=True),sa.Column('project_id',sa.String(),sa.ForeignKey('projects.id'),nullable=False),sa.Column('customer_id',sa.String(),sa.ForeignKey('customers.id'),nullable=True),sa.Column('customer_key',sa.String(),nullable=False),sa.Column('name',sa.String(),nullable=False),sa.Column('environment',sa.String(),nullable=False),sa.Column('status',sa.String(),nullable=False),sa.Column('deployer_ids',sa.JSON()),sa.Column('source_reference',sa.JSON()),sa.Column('version',sa.Integer(),nullable=False)]
    for name in ('server_ip','server_username','database_username','database_schema','created_at','updated_at','last_deployed_at'):columns.append(sa.Column(name,sa.String(),nullable=True))
    for name in ('server_secret','database_secret','source_secret','database_address','deploy_directory','backup_instructions','restart_instructions','update_instructions','build_instructions','notes'):columns.append(sa.Column(name,sa.Text()))
    columns += [sa.Column('created_by',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.Column('updated_by',sa.String(),sa.ForeignKey('users.id'),nullable=False),sa.UniqueConstraint('project_id','customer_key','environment','name')]
    op.create_table('deployments',*columns)

def downgrade():
    raise RuntimeError('部署档案包含受控凭据，降级请恢复已验证备份')
