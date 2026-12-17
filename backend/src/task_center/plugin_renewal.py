"""Renew active interactive pairings, never manually issued or OAuth credentials."""
from datetime import datetime, timedelta, timezone

from task_center.entrypoints.mcp.service import utc
from task_center.models import AuditEvent, User

PAIRING_LIFETIME_DAYS = 90
RENEW_WINDOW_DAYS = 14


def renew_from_heartbeat(db, actor, credential, device, *, now=None):
    # Called under dispatch's BEGIN IMMEDIATE, after bearer and device checks.
    if (not credential.active or not credential.expires_at or credential.id.startswith('oauth_')
            or credential.created_by != actor.id or not actor.project_ids or device.paused
            or credential.name != f'DevFlow · {device.client}'
            or 'workbench:read' not in credential.scopes):
        return False
    user = db.get(User, actor.id)
    if not user or not user.active or user.must_change_password or user.role == 'viewer':
        return False
    now = now or datetime.now(timezone.utc)
    try:
        remaining = utc(credential.expires_at) - now
    except (ValueError, TypeError, AttributeError):
        return False
    if not timedelta(0) < remaining <= timedelta(days=RENEW_WINDOW_DAYS):
        return False
    # Legacy interactive keys have a server-only scope. The name of a manually
    # created read-only credential is not evidence of browser pairing.
    if not credential.id.startswith('pair_') and 'workbench:execute' not in credential.scopes:
        return False
    previous = credential.expires_at
    credential.expires_at = (now + timedelta(days=PAIRING_LIFETIME_DAYS)).isoformat()
    db.add(AuditEvent(actor_id=actor.id, action='agent.credential.renew',
                      details={'credential_id': credential.id, 'previous_expires_at': previous,
                               'expires_at': credential.expires_at}))
    return True
