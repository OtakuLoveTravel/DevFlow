"""执行步骤、交接证据、模板快照及受控操作。"""
from alembic import op
import sqlalchemy as sa

revision = '0035'
down_revision = '0034'
branch_labels = None
depends_on = None


def strings(names):
    return [sa.Column(name, sa.String(), nullable=False) for name in names.split()]


def task_key(primary=False):
    return sa.Column('task_id', sa.String(), sa.ForeignKey('tasks.id'), primary_key=primary,
                     nullable=False, index=not primary)


def upgrade():
    op.create_table('execution_step_events', sa.Column('cursor', sa.Integer(), primary_key=True),
                    task_key(), *strings('user_id credential_id request_id attempt_id step_id '
                                         'session_alias kind summary occurred_at received_at'),
                    sa.UniqueConstraint('credential_id', 'request_id'))
    op.create_table('execution_handoffs', sa.Column('id', sa.String(), primary_key=True),
                    task_key(), *strings('user_id lease_id state created_at'),
                    sa.Column('version', sa.Integer(), nullable=False),
                    sa.Column('evidence', sa.JSON(), nullable=False), sa.UniqueConstraint('lease_id'))
    op.create_table('execution_flows', task_key(True), *strings('created_at'),
                    sa.Column('snapshot', sa.JSON(), nullable=False),
                    sa.Column('children', sa.JSON(), nullable=False))
    op.create_table('execution_nodes', task_key(True), *strings('node_id'),
                    sa.Column('root_id', sa.String(), sa.ForeignKey('execution_flows.task_id'), nullable=False, index=True),
                    sa.Column('workspace', sa.String(), nullable=False, index=True))
    op.create_table('execution_operations', sa.Column('id', sa.String(), primary_key=True),
                    task_key(), *strings('user_id request_id action digest created_at'),
                    sa.Column('result', sa.JSON(), nullable=False),
                    sa.UniqueConstraint('user_id', 'request_id'))


def downgrade():
    for table in ('execution_operations', 'execution_nodes', 'execution_flows', 'execution_handoffs', 'execution_step_events'):
        op.drop_table(table)
