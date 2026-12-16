revision = '0033'
down_revision = '0032'
branch_labels = None
depends_on = None


from alembic import op


def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS flow_refs (seq INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, event_id VARCHAR NOT NULL UNIQUE)')
    op.execute('''CREATE TRIGGER IF NOT EXISTS index_task_event AFTER INSERT ON task_events
                  BEGIN INSERT INTO flow_refs(event_id) VALUES (NEW.id); END''')
    op.execute('''INSERT OR IGNORE INTO flow_refs(event_id)
                  SELECT id FROM task_events ORDER BY created_at, rowid''')
    op.execute('''CREATE TABLE IF NOT EXISTS inbox_states (
        user_id VARCHAR NOT NULL, key VARCHAR NOT NULL, value JSON NOT NULL, PRIMARY KEY(user_id,key))''')
    op.execute('''CREATE TABLE IF NOT EXISTS message_rules (
        id VARCHAR PRIMARY KEY NOT NULL, owner VARCHAR NOT NULL, spec JSON NOT NULL,
        enabled BOOLEAN NOT NULL, version INTEGER NOT NULL)''')
    op.execute('''CREATE TABLE IF NOT EXISTS message_runs (
        id VARCHAR PRIMARY KEY NOT NULL, rule_id VARCHAR NOT NULL, slot VARCHAR NOT NULL,
        status VARCHAR NOT NULL, tasks JSON NOT NULL, created_at VARCHAR NOT NULL, UNIQUE(rule_id,slot))''')


def downgrade():
    op.execute('DROP TRIGGER IF EXISTS index_task_event')
    for table in ('message_runs', 'message_rules', 'inbox_states', 'flow_refs'):
        op.drop_table(table)
