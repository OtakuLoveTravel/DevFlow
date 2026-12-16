"""F08 正式材料批次在自动清理、确认重算和隔离恢复后仍引用原件。"""
from datetime import UTC, datetime, timedelta
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from task_center import extended
from task_center.content06 import Revision
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.feature06 import invoke
from task_center.integrations import operations as ops, retention
from task_center.models import File
from test_backup_retention import attachment
from test_extended import ext_ctx


@pytest.fixture
def source(ext_ctx):
    db, admin, member, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    record = db.get(File, 'a')
    record.kind, record.filename = 'source', 'a.txt'
    record.parse_status, record.text = 'parsed', 'attachment evidence'
    record.created_at = '2020-01-01T00:00:00Z'
    db.commit()
    extended.save_retention(dict(audit_retention_days=None, file_retention_days=1), db, actor)
    return db, actor, principal_for_user(member), root


def create_batch(db, actor):
    result = invoke(db,actor,'create_material_drafts',dict(project_id='project',request_id='batch',
                    file_id='a',owner_team_id='team',items=[dict(line=1,title='确认交付材料')]))
    db.commit()
    return dict(project_id='project',batch_id=result['batch_id'])


def test_link_after_preview_invalidates_cleanup_and_automatic_run_preserves_evidence(source):
    db, actor, other, root = source
    stale = extended.cleanup_preview(db, actor)
    assert stale['files'] == 1
    batch = create_batch(db, actor)
    with pytest.raises(AppError) as err:
        extended.cleanup_execute({'token':stale['token']}, db, actor)
    assert err.value.code == 'CLEANUP_CHANGED'
    assert extended.cleanup_preview(db,actor)['files'] == 0
    retention.run_due(db, datetime.now(UTC)+timedelta(days=2))
    assert db.get(File,'a') and (root/'files/a.txt').exists()
    assert invoke(db,actor,'batch_details',batch)['items'][0]['original']=='attachment evidence'
    with pytest.raises(AppError):
        invoke(db,other,'batch_details',batch)


@pytest.mark.parametrize(('kind','body','protected'), [
    ('material',{'file_id':'a'},True),  # 历史批次无摘要或场景版本
    ('material',{'file_id':None,'items':[{'original':'a'}]},False),
    ('material',{'file_id':'other','note':{'file_id':'a'}},False),
    ('knowledge',{'file_id':'a','solution':'a'},False),
    ('feedback',{'note':'a'},False),
])
def test_only_explicit_material_refs_pin_files(source,kind,body,protected):
    db, actor, _, root = source
    db.add(Revision(kind=kind,actor_id=actor.id,stream='older',project_id='project',version=1,body=body))
    db.commit()
    plan = extended.cleanup_preview(db,actor)
    assert plan['files']==int(not protected)
    extended.cleanup_execute({'token':plan['token']},db,actor)
    assert (root/'files/a.txt').exists() is protected


def test_legacy_database_without_materials_keeps_original_cleanup(source):
    db, actor, _, _ = source
    Revision.__table__.drop(db.connection())
    db.commit()
    assert extended.cleanup_preview(db,actor)['files']==1


def test_restored_database_recomputes_references_from_its_own_revisions(source,tmp_path,monkeypatch):
    db, actor, other, root=source
    batch=create_batch(db,actor)
    backup=ops.create_backup(db,actor)
    restored=tmp_path/'isolated'
    ops.restore_backup(root/'backups'/backup['id'],restored)
    engine=create_engine('sqlite:///'+str(restored/'db/task-center.sqlite3'))
    monkeypatch.setattr(ops,'DATA_DIR',restored)
    try:
        with Session(engine) as copy:
            assert extended.cleanup_preview(copy,actor)['files']==0
            assert invoke(copy,actor,'batch_details',batch)['file_id']=='a'
            with pytest.raises(AppError):
                invoke(copy,other,'batch_details',batch)
            # 模拟隔离副本中材料到期并移除引用，下一次预览须按副本的实时数据重算。
            row = copy.scalar(select(Revision).filter_by(kind='material',stream=batch['batch_id']))
            row.body = dict(row.body,file_id=None)
            copy.commit()
            assert extended.cleanup_preview(copy,actor)['files']==1
            assert extended.cleanup_preview(db,actor)['files']==0
    finally:
        engine.dispose()


def test_project_expiry_unlinks_original_then_site_cleanup_keeps_task(source):
    from task_center.material_policy import expire_due
    from task_center.models import Task
    db, actor, _, root=source
    invoke(db,actor,'save_material_policy',dict(project_id='project',request_id='limit-days',
           expected_revision=None,retention_days=1,allow_sharing=False))
    batch=create_batch(db,actor)
    task_id=invoke(db,actor,'batch_details',batch)['items'][0]['id']
    assert extended.cleanup_preview(db,actor)['files']==0
    assert expire_due(db,datetime.now(UTC)+timedelta(days=2))==1
    assert (root/'files/a.txt').exists()
    plan=extended.cleanup_preview(db,actor)
    assert plan['files']==1
    extended.cleanup_execute({'token':plan['token']},db,actor)
    assert not (root/'files/a.txt').exists()
    assert db.get(Task,task_id).status=='draft'
