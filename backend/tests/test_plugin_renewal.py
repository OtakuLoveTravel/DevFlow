from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import AuditEvent, User
from test_mcp import mcp_db


@pytest.mark.parametrize('mode,renew', [('paired', True), ('manual', False),
                                        ('expired', False), ('revoked', False),
                                        ('disabled', False), ('fresh', False)])
def test_heartbeat_slides_only_valid_pairing(mcp_db, mode, renew):
    factory = mcp_db['factory']
    now = datetime.now(timezone.utc)
    with factory() as db:
        spec = dict(name='DevFlow · codex', user_id='alice', project_ids=['p1'],
                    scopes=['workbench:read','tasks:read'])
        key = issue_credential(db, mcp_db['alice'], spec, paired=mode!='manual')
        old = (now + timedelta(days={'expired':-1, 'fresh':45}.get(mode,3))).isoformat()
        credential = db.get(AgentCredential, key['id'])
        credential.expires_at = old
        if mode == 'revoked':
            credential.active = False
        if mode == 'disabled':
            db.get(User,'alice').active = False
        db.commit()
    args = dict(request_id='heartbeat',client='codex',version='2.1.4',name='DevFlow · codex',
                enabled=False,capabilities=['workbench'])
    if mode in ('expired','revoked','disabled'):
        with pytest.raises(AppError):
            dispatch(key['token'],'device_heartbeat',args)
    else:
        dispatch(key['token'],'device_heartbeat',args)
        dispatch(key['token'],'device_heartbeat',{**args,'request_id':'heartbeat-again'})
    with factory() as db:
        credential = db.get(AgentCredential, key['id'])
        assert credential.scopes == spec['scopes']
        assert credential.project_ids == spec['project_ids']
        if renew:
            assert timedelta(days=89) < datetime.fromisoformat(credential.expires_at)-now <= timedelta(days=91)
        else:
            assert credential.expires_at == old
        events = list(db.scalars(select(AuditEvent).where(AuditEvent.action=='agent.credential.renew')))
        assert len(events) == int(renew)
