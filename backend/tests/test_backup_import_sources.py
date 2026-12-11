import hashlib,json,sqlite3
import pytest
from test_extended import ext_ctx
from task_center.models import ImportBatch
from task_center.core.security import principal_for_user
from task_center.core.errors import AppError

def add_source(db,admin,root):
    raw=b'original workbook source bytes';digest=hashlib.sha256(raw).hexdigest()
    (root/'imports').mkdir(exist_ok=True);(root/'imports'/'source.xlsx').write_bytes(raw)
    (root/'imports'/'source.credentials.json').write_text('private bootstrap passwords')
    batch=ImportBatch(id='source-batch',source_name='来源.xlsx',source_sha256=digest,source_storage_key='source.xlsx',created_by=admin.id,status='applied');db.add(batch);db.commit();return batch,raw

def test_online_backup_restores_referenced_workbook_not_credentials(ext_ctx,monkeypatch):
    from task_center.integrations.operations import create_backup,restore_backup
    from task_center import imports
    db,admin,_,_,_,root=ext_ctx;batch,raw=add_source(db,admin,root)
    result=create_backup(db,principal_for_user(admin));backup=root/'backups'/result['storage_key']
    assert result['manifest']['schema_version']==2
    assert len(result['manifest']['import_sources'])==1
    assert not (backup/'imports'/'source.credentials.json').exists()
    target=root/'restored-with-source';restored=restore_backup(backup,target)
    assert restored['import_sources']==1
    assert (target/'imports'/'source.xlsx').read_bytes()==raw
    monkeypatch.setattr(imports,'DATA_DIR',target)
    assert imports.source_path(batch).read_bytes()==raw

@pytest.mark.parametrize('failure',['missing','changed','unsafe'])
def test_backup_missing_corrupted_or_unsafe_source_fails_without_partial_backup(ext_ctx,failure):
    from task_center.integrations.operations import create_backup
    db,admin,_,_,_,root=ext_ctx;batch,_=add_source(db,admin,root)
    if failure=='missing':(root/'imports'/'source.xlsx').unlink()
    elif failure=='changed':(root/'imports'/'source.xlsx').write_bytes(b'changed')
    else:batch.source_storage_key='../source.xlsx';db.commit()
    with pytest.raises(AppError) as e:create_backup(db,principal_for_user(admin))
    assert e.value.code in ('BACKUP_SOURCE_MISSING','BACKUP_INVALID')
    assert not list((root/'backups').iterdir())

def test_restore_rejects_missing_source_manifest_and_corruption(ext_ctx):
    from task_center.integrations.operations import create_backup,restore_backup
    db,admin,_,_,_,root=ext_ctx;add_source(db,admin,root)
    result=create_backup(db,principal_for_user(admin));backup=root/'backups'/result['storage_key'];manifest=backup/'manifest.json';original=manifest.read_text()
    value=json.loads(original);value.pop('import_sources',None);value['schema_version']=1;manifest.write_text(json.dumps(value))
    with pytest.raises(AppError) as e:restore_backup(backup,root/'bad-v1')
    assert e.value.code=='BACKUP_INVALID' and not (root/'bad-v1').exists()
    manifest.write_text(original);(backup/'imports'/'source.xlsx').write_bytes(b'tampered')
    with pytest.raises(AppError) as e:restore_backup(backup,root/'bad-file')
    assert e.value.code=='BACKUP_INVALID' and not (root/'bad-file').exists()
