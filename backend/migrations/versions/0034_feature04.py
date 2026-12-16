"""项目活动、证据快照与风险反馈。"""
from alembic import op
import sqlalchemy as sa

revision = '0034'
down_revision = '0033'
branch_labels = None
depends_on = None


def field(name, kind=sa.String):
    return sa.Column(name, kind, nullable=False)


def link(name, table, nullable=False):
    return sa.Column(name, sa.String, sa.ForeignKey(table + '.id'), nullable=nullable)


def project_table(name, *fields):
    op.create_table(name, sa.Column('id', sa.String, primary_key=True),
                    link('project_id', 'projects'), *fields, if_not_exists=True)


def upgrade():
    project_table('activity_sources', field('name'), field('enabled', sa.Boolean),
                  field('token_hash'), link('owner', 'users'),
                  sa.UniqueConstraint('project_id', 'name'))
    project_table('development_activities', field('source'), field('event_id'),
                  link('task_id', 'tasks', True), link('actor_id', 'users'),
                  field('occurred_at'), field('kind'), field('evidence_ref'), field('automated', sa.Boolean), sa.Column('outcome', sa.String),
                  field('version', sa.Integer), field('history', sa.JSON),
                  sa.UniqueConstraint('project_id', 'source', 'event_id'))
    project_table('evidence_briefs', link('actor_id', 'users'), field('created_at'),
                  field('content', sa.JSON))
    project_table('project_risk_settings', link('actor_id', 'users'), field('key'),
                  field('disabled', sa.Boolean), field('updated_at'),
                  sa.UniqueConstraint('project_id', 'key'))


def downgrade():
    for name in ('project_risk_settings', 'evidence_briefs', 'development_activities', 'activity_sources'):
        op.drop_table(name)
