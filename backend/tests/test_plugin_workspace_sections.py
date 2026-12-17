from datetime import datetime, timedelta, timezone

import pytest

from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, issue_credential
from task_center.models import Customer, ProjectCustomer, ProjectMember, User
from test_mcp import mcp_db
from sqlalchemy import select


def provision(ctx, *, account='alice', opted=True):
    with ctx['factory']() as db:
        who = ctx[account]
        key = issue_credential(db, who, dict(name='DevFlow · codex', user_id=who.id,
                               project_ids=['p1'], scopes=['tasks:read','workbench:read']))
        stored = db.get(AgentCredential, key['id'])
        if opted:
            stored.scopes = [*stored.scopes, 'workspace:read']
            db.commit()
        return key


def read(key, section, project_id='p1', **options):
    return dispatch(key['token'], 'get_workspace_section',
                    dict(section=section, project_id=project_id, **options))['data']


def test_workspace_sections_intersect_live_account_and_grant(mcp_db):
    token = provision(mcp_db)
    assert read(token, 'projects')['items'][0]['title'] == '项目一'
    assert read(token, 'schedule')['items'] == []
    for key, section, project in [(provision(mcp_db, opted=False), 'projects', 'p1'),
                                   (token, 'projects', 'p2'), (token, 'organization', 'p1'),
                                   (token, 'customers', 'p1'), (token, 'branches', 'p1')]:
        with pytest.raises(AppError) as found:
            read(key, section, project)
        assert found.value.code == 'FORBIDDEN'
    with mcp_db['factory']() as db:
        db.get(User, 'alice').active = False
        db.commit()
    with pytest.raises(AppError) as found:
        read(token, 'projects')
    assert found.value.code == 'UNAUTHENTICATED'


def test_admin_directory_is_project_bounded_and_does_not_return_private_metadata(mcp_db):
    with mcp_db['factory']() as db:
        db.add_all([Customer(id='c1', name='机构一', description='私人描述'),
                    Customer(id='c2', name='机构二')])
        db.flush()
        db.add_all([ProjectCustomer(project_id='p1', customer_id='c1', git_branch='release/demo'),
                    ProjectCustomer(project_id='p2', customer_id='c2', git_branch='private/other')])
        db.commit()
    token = provision(mcp_db, account='admin')
    assert [a['title'] for a in read(token, 'organization')['items']] == ['一队']
    assert [a['title'] for a in read(token, 'customers')['items']] == ['机构一']
    assert read(token, 'branches')['items'][0]['detail'] == 'release/demo'
    assert '私人描述' not in str(read(token, 'customers'))
    assert 'private/other' not in str(read(token, 'branches'))


def test_pairing_expiry_is_not_browser_session_expiry(mcp_db):
    token = provision(mcp_db)
    with mcp_db['factory']() as db:
        db.get(AgentCredential, token['id']).expires_at = (datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
        db.commit()
    with pytest.raises(AppError) as found:
        read(token, 'projects')
    assert found.value.code == 'CREDENTIAL_EXPIRED'


def test_project_role_changes_are_effective_without_repairing(mcp_db):
    token = provision(mcp_db)
    def role(value):
        with mcp_db['factory']() as db:
            db.scalar(select(ProjectMember).filter_by(project_id='p1',user_id='alice')).role = value
            db.commit()
    summary = read(token, 'projects')
    assert not summary['can_team_report'] and 'organization' not in summary['available_sections']
    team_report = dict(project_id='p1', week_start='2026-12-14', team=True)
    with pytest.raises(AppError):
        dispatch(token['token'], 'get_weekly_report', team_report)
    role('manager')
    assert read(token, 'projects')['can_team_report']
    assert dispatch(token['token'], 'get_weekly_report', team_report)['data']['team']
    role('member')
    assert not read(token, 'projects')['can_team_report']
    with pytest.raises(AppError):
        dispatch(token['token'], 'get_weekly_report', team_report)
