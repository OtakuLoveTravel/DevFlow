"""Offline isolation shared by rotating backups, recovery points and their previews."""
from task_center.codex_relay import LIVE
from task_center.core.errors import AppError


# Use the same scope for changes and the independent check before publishing a volume.
_ISOLATION = {
    'web_sessions': (None, '1'),
    'email_verifications': (None, '1'),
    'task_intents': (None, 'consumed_at IS NULL'),
    'mcp_oauth_grants': (None, '1'),
    'codex_relays': ("state='revoked'", "state IN (" + ",".join("?" for _ in (*LIVE, 'pending')) + ")"),
    'agent_credentials': ('active=0', 'active=1'),
    'task_leases': ('active=0', 'active=1'),
    'agent_devices': ('enabled=0, paused=1', 'enabled=1 OR paused=0'),
    'opc_pilots': ('enabled=0, version=version+1', 'enabled=1'),
    'agent_run_requests': ("status='cancelled'", "status IN ('pending','failed')"),
    'message_rules': ('enabled=0', 'enabled=1'),
    'activity_sources': ('enabled=0', 'enabled=1'),
    'report_subscriptions': ('enabled=0', 'enabled=1'),
    'mail_accounts': ("status='disabled'", "status!='disabled'"),
    'notification_outbox': ("status='cancelled'", "status NOT IN ('sent','cancelled')"),
    'settings': (None, "key='recovery_points_v1'"),
}


def _scopes(conn):
    tables = {name for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table, (values, condition) in _ISOLATION.items():
        if table in tables:
            yield table, values, condition, (*LIVE, 'pending') if table == 'codex_relays' else ()


def _quarantine(conn):
    counts = {}
    for table, values, condition, params in _scopes(conn):
        sql = f'UPDATE {table} SET {values}' if values else f'DELETE FROM {table}'
        counts[table] = conn.execute(f'{sql} WHERE {condition}', params).rowcount
    return counts


def _verify_isolation(conn):
    for table, _, condition, params in _scopes(conn):
        if conn.execute(f'SELECT 1 FROM {table} WHERE {condition} LIMIT 1', params).fetchone():
            raise AppError('ISOLATION_FAILED', '恢复副本隔离检查失败，已停止生成新卷', 409)


def isolate_copy(conn):
    counts = _quarantine(conn)
    _verify_isolation(conn)
    return counts
