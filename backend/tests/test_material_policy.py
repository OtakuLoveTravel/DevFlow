from datetime import UTC, datetime, timedelta

from sqlalchemy import select
import pytest

from task_center.content06 import Revision
from task_center.core.errors import AppError
from task_center.feature06 import invoke
from task_center.models import File, ProjectMember, Task, User
from test_mcp import mcp_db


def service(db, ctx):
    def call(action, who='alice', **fields):
        return invoke(db, ctx[who], action, dict(project_id='p1', **fields))
    return call


def create(call, key='note', **kw):
    return call('create_material_drafts', request_id=key, text='客户补交材料\n仅供作者参考',
                owner_team_id='team1', items=[dict(line=1, title='跟进资料')], **kw)


def policy(call, previous=None, key='policy', sharing=True, days=7):
    return call('save_material_policy', 'admin', request_id=key, expected_revision=previous,
                allow_sharing=sharing, retention_days=days)


def share(call, batch, current, expected=None, enabled=True, key='share'):
    return call('set_material_sharing', batch_id=batch['batch_id'], request_id=key,
                policy_revision=current['revision'], expected_revision=expected, shared=enabled)


def test_only_explicit_consent_and_current_permissions_allow_reading_selected_material(mcp_db):
    with mcp_db['factory']() as db:
        call = service(db, mcp_db)
        assert call('options')['material_policy']['allow_sharing'] is False
        with pytest.raises(AppError):
            call('save_material_policy', request_id='bad', expected_revision=None, allow_sharing=True,
                 retention_days=None)
        current = policy(call)
        assert policy(call) == current
        with pytest.raises(AppError) as err:
            policy(call, key='stale')
        assert err.value.status == 409
        batch = create(call)
        ident = batch['batch_id']
        assert not call('options', 'admin')['batches']
        with pytest.raises(AppError):
            call('batch_details', 'admin', batch_id=ident)
        grant = share(call, batch, current)
        assert grant == share(call, batch, current)
        assert call('options', 'admin')['batches'][0]['shared']
        details = call('batch_details', 'admin', batch_id=ident)
        assert details['items'][0]['original'] == '客户补交材料'
        assert '仅供作者' not in str(details) and 'source_digest' not in details
        assert not details['can_share']
        with pytest.raises(AppError):
            call('set_material_sharing','admin', request_id='impersonate', batch_id=ident, shared=True,
                 expected_revision=grant['revision'], policy_revision=current['revision'])
        revoked = share(call, batch, current, grant['revision'], False, 'stop')
        assert not call('options', 'admin')['batches']
        with pytest.raises(AppError):
            share(call, batch, current, grant['revision'], True, 'old-tab')
        share(call, batch, current, revoked['revision'], True, 'renew')
        db.get(User, 'alice').active = False
        db.flush()
        assert not call('options', 'admin')['batches']
        with pytest.raises(AppError):
            call('batch_details', 'admin', batch_id=ident)
        db.get(User, 'alice').active = True
        db.flush()
        db.delete(db.scalar(select(ProjectMember).filter_by(project_id='p1', user_id='alice')))
        db.flush()
        assert not call('options', 'admin')['batches']


def test_project_policy_change_invalidates_consent_and_pending_preview(mcp_db):
    with mcp_db['factory']() as db:
        call = service(db, mcp_db)
        current = policy(call)
        batch = create(call)
        grant = share(call, batch, current)
        preview = call('extract_material', text='客户补交材料\n仅供作者参考')
        stopped = policy(call, current['revision'], 'restrict', False)
        assert not call('options', 'admin')['batches']
        policy(call, stopped['revision'], 'again')
        assert not call('options', 'admin')['batches']
        with pytest.raises(AppError):
            share(call, batch, current, grant['revision'], True, 'another')
        with pytest.raises(AppError) as err:
            create(call, 'outdated', source_digest=preview['source_digest'])
        assert err.value.status == 409
        assert db.query(Task).count()==1


def test_expiry_blocks_read_before_cleanup_and_removes_only_expired_excerpts(mcp_db, monkeypatch):
    from task_center import material_policy
    with mcp_db['factory']() as db:
        call = service(db, mcp_db)
        old = create(call, 'old')
        current = policy(call, days=1)
        batch = create(call)
        ident = batch['batch_id']
        share(call, batch, current)
        row = db.scalar(select(Revision).filter_by(stream=ident, kind='material'))
        assert row.body['expires_at']
        db.commit()
        future = datetime.now(UTC)+timedelta(days=2)
        monkeypatch.setattr(material_policy, 'clock', lambda: future)
        assert [r['id'] for r in call('options')['batches']] == [old['batch_id']]
        assert not call('options', 'admin')['batches']
        for who in ['alice','admin']:
            with pytest.raises(AppError):
                call('batch_details', who, batch_id=ident)
        assert material_policy.expire_due(db, future)==1
        assert material_policy.expire_due(db, future)==0
        db.expire_all()
        assert '客户补交材料' not in str(row.body) and not row.body.get('file_id')
        assert row.body['expired'] and 'source_digest' not in row.body
        assert call('batch_details', batch_id=old['batch_id'])['items'][0]['original']=='客户补交材料'
        assert db.query(Task).count()==2


def test_private_upload_is_never_shared_and_missing_source_removes_the_batch_from_options(mcp_db):
    with mcp_db['factory']() as db:
        call = service(db, mcp_db)
        current = policy(call)
        f = File(id='source', filename='minutes.txt', kind='source', ready=True, text='文件原文',
                 parse_status='parsed', shared=False, created_by='alice')
        db.add(f)
        db.flush()
        batch = create(call, file_id=f.id)
        assert not call('batch_details', batch_id=batch['batch_id'])['can_share']
        with pytest.raises(AppError):
            share(call,batch,current)
        f.ready=False
        db.flush()
        assert not call('options')['batches']
        with pytest.raises(AppError):
            call('batch_details', batch_id=batch['batch_id'])


@pytest.mark.parametrize('days', [0, -1, True, 36501])
def test_invalid_retention_rejected(mcp_db, days):
    with mcp_db['factory']() as db:
        with pytest.raises(AppError) as err:
            policy(service(db,mcp_db),days=days)
        assert err.value.status==422
