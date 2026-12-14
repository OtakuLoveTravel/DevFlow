"""An operation can replace a verified application backup, never the running data."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from test_backup_import_sources import add_source
from test_extended import ext_ctx, ext_draft
from task_center import extended
from task_center.core.errors import AppError
from task_center.core.security import principal_for_user
from task_center.integrations import operations as ops
from task_center.integrations.records import BackupManifest
from task_center.models import EmailVerification, File, Task, WebSession


def attachment(db, root):
    raw = b"attachment evidence"
    (root / "files" / "a.txt").write_bytes(raw)
    db.add(File(id="a", storage_key="a.txt", created_by="admin", ready=True,
                size=len(raw), sha256=hashlib.sha256(raw).hexdigest()))
    db.commit()


def ids(db):
    return list(db.scalars(select(BackupManifest.id)))


def test_rotation_keeps_one_record_and_directory_without_touching_migration_or_external_files(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    add_source(db, admin, root)
    archives = root / "backups"
    migration = archives / "pre-migration-20260101T000000.sqlite3"
    migration.write_bytes(b"migration")
    unmanaged = archives / ("a" * 32)
    unmanaged.mkdir()
    (unmanaged / "manual").write_text("not managed")
    first = extended.backup_operation(db, actor)
    second = extended.backup_operation(db, actor)
    assert ids(db) == [second["id"]]
    assert set(archives.iterdir()) == {migration, unmanaged, archives / second["id"]}
    assert migration.read_bytes() == b"migration"
    assert (unmanaged / "manual").read_text() == "not managed"
    assert extended.list_backups(db, actor) == [second]
    assert extended.get_operation_status(db, actor)["latest_backup"] == second
    assert second["file_count"] == second["import_source_count"] == 1
    assert not (archives / first["id"]).exists()
    target = root / "offline"
    ops.restore_backup(archives / second["id"], target)
    with sqlite3.connect(target / "db/task-center.sqlite3") as restored:
        assert restored.execute("SELECT COUNT(*) FROM backup_manifests").fetchone() == (0,)


@pytest.mark.parametrize("failure", ["source", "copy", "manifest", "publish"])
def test_failure_keeps_previous_verified_copy(ext_ctx, monkeypatch, failure):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    first = ops.create_backup(db, actor)
    original_copy = ops.shutil.copy2
    original_write = Path.write_text

    def corrupt_copy(src, dest, *args, **kwargs):
        result = original_copy(src, dest, *args, **kwargs)
        if Path(dest).name == "a.txt":
            Path(dest).write_bytes(b"tampered")
        return result

    def corrupt_manifest(path, *args, **kwargs):
        if path.name == "manifest.json":
            return original_write(path, "{}")
        return original_write(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        if failure == "source":
            (root / "files/a.txt").unlink()
        elif failure == "copy":
            patch.setattr(ops.shutil, "copy2", corrupt_copy)
        elif failure == "manifest":
            patch.setattr(Path, "write_text", corrupt_manifest)
        else:
            commit = db.commit

            def abort_publication():
                if any(isinstance(item, BackupManifest) for item in db.new):
                    raise RuntimeError("write failed")
                commit()
            patch.setattr(db, "commit", abort_publication)
        with pytest.raises((AppError, RuntimeError)):
            ops.create_backup(db, actor)
    db.rollback()
    assert ids(db) == [first["id"]]
    assert list((root / "backups").iterdir()) == [root / "backups" / first["id"]]
    assert ops.restore_backup(root / "backups" / first["id"], root / "offline")["restored"]


def test_restore_preview_uses_selected_snapshot_no_live_writes_and_no_second_volume(ext_ctx):
    db, admin, alice, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    add_source(db, admin, root)
    ext_draft(db, admin)
    first = ops.create_backup(db, actor)
    selected = ops.create_backup(db, actor)
    ext_draft(db, admin, "later")
    before = set(root.rglob("*"))
    with pytest.raises(AppError) as err:
        extended.preview_backup_restore(selected["id"], db, principal_for_user(alice))
    assert err.value.status == 403
    for stale in (first["id"], "../db", "not-a-backup"):
        with pytest.raises(AppError) as err:
            extended.preview_backup_restore(stale, db, actor)
        assert err.value.status in (404, 409)
    actual = extended.preview_backup_restore(selected["id"], db, actor)
    assert actual == {"backup_id": selected["id"], "verified": True, "files": 1, "import_sources": 1,
                      "tasks": 1, "users": 3, "projects": 1, "report_snapshots": 0}
    assert set(root.rglob("*")) == before
    assert len(list(db.scalars(select(Task)))) == 2
    assert ids(db) == [selected["id"]]


def test_restore_rejects_a_manifest_that_omits_an_attachment_or_uses_symlinks(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    attachment(db, root)
    record = ops.create_backup(db, actor)
    directory = root / "backups" / record["id"]
    path = directory / "manifest.json"
    original = path.read_bytes()
    path.write_text(json.dumps({**record["manifest"], "files": []}))
    with pytest.raises(AppError, match="附件"):
        ops.restore_backup(directory, root / "invalid")
    assert not (root / "invalid").exists()
    with pytest.raises(AppError):
        extended.preview_backup_restore(record["id"], db, actor)
    path.write_bytes(original)
    (directory / "files").rename(directory / "elsewhere")
    (directory / "files").symlink_to(directory / "elsewhere")
    with pytest.raises(AppError):
        extended.preview_backup_restore(record["id"], db, actor)


def test_locked_backup_and_recovery_do_not_race(ext_ctx):
    db, admin, _, _, _, _ = ext_ctx
    actor = principal_for_user(admin)
    item = ops.create_backup(db, actor)
    with ops.backup_lock():
        for other in (lambda: ops.create_backup(db, actor),
                      lambda: extended.preview_backup_restore(item["id"], db, actor)):
            with pytest.raises(AppError) as err:
                other()
            assert err.value.code == "BACKUP_BUSY" and err.value.status == 409
    assert ids(db) == [item["id"]]


def test_existing_install_has_one_choice_and_prune_requires_the_verified_latest(ext_ctx, monkeypatch):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    with monkeypatch.context() as patch:
        patch.setattr(ops, "_prune_previous", lambda *args: 0)
        first, latest = ops.create_backup(db, actor), ops.create_backup(db, actor)
    assert len(ids(db)) == 2
    assert latest.pop("cleanup_pending") is True
    assert extended.list_backups(db, actor) == [latest]
    assert extended.get_operation_status(db, actor)["latest_backup"] == latest
    with pytest.raises(AppError):
        ops.retain_latest_backup(db, first["id"])
    path = root / "backups" / latest["id"] / "manifest.json"
    original = path.read_bytes()
    path.write_text("{}")
    with pytest.raises(AppError):
        ops.retain_latest_backup(db, latest["id"])
    assert len(ids(db)) == 2
    assert (root / "backups" / first["id"]).is_dir()
    path.write_bytes(original)
    assert ops.retain_latest_backup(db, latest["id"]) == 1
    assert ids(db) == [latest["id"]]
    assert list((root / "backups").iterdir()) == [path.parent]
    assert ops.retain_latest_backup(db, latest["id"]) == 0


def test_rotation_skips_unowned_paths_and_foreign_files(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    first = ops.create_backup(db, actor)
    unknown = root / "backups" / first["id"] / "keep.me"
    unknown.write_text("manual file")
    db.add(BackupManifest(id="old", storage_key="../files", manifest={}, created_by="admin", created_at="2000"))
    db.commit()
    outside = root / "files/keep.me"
    outside.write_text("evidence")
    latest = ops.create_backup(db, actor)
    assert extended.list_backups(db, actor)[0]["id"] == latest["id"]
    assert unknown.read_text() == "manual file" and outside.read_text() == "evidence"
    assert set(ids(db)) == {"old", first["id"], latest["id"]}


def test_restore_script_is_in_both_runtime_images():
    deploy = Path(__file__).resolve().parents[2] / "deploy"
    for name in ("Dockerfile", "Dockerfile.prebuilt"):
        assert "scripts/restore.py" in (deploy / name).read_text()


def test_cli_restores_to_empty_target_even_when_environment_points_at_it(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    record = ops.create_backup(db, principal_for_user(admin))
    script = Path(__file__).resolve().parents[2] / "scripts" / "restore.py"
    target = root / "new-volume"
    target.mkdir()
    command = [sys.executable, str(script), str(root / "backups" / record["id"]), str(target)]
    env = dict(os.environ, TASK_CENTER_DATA_DIR=str(target))
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (target / "db/task-center.sqlite3").is_file()
    result = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "空目录" in result.stderr and "Traceback" not in result.stderr


def test_restored_copy_does_not_bring_back_sessions_or_verification_codes(ext_ctx):
    db, admin, _, _, _, root = ext_ctx
    db.add(WebSession(user_id=admin.id, token_hash="test", csrf="token"))
    db.add(EmailVerification(user_id=admin.id, token_hash="test-code"))
    db.commit()
    item = ops.create_backup(db, principal_for_user(admin))
    target = root / "fresh"
    ops.restore_backup(root / "backups" / item["id"], target)
    with sqlite3.connect(target / "db/task-center.sqlite3") as restored:
        for kind in (WebSession, EmailVerification):
            assert restored.execute(f"SELECT count(*) FROM {kind.__tablename__}").fetchone() == (0,)
            assert len(list(db.scalars(select(kind)))) == 1


def test_rotation_registry_failure_is_nonfatal_and_next_creation_retries(ext_ctx, monkeypatch):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    first = ops.create_backup(db, actor)
    commit = db.commit

    def fail_cleanup():
        if db.deleted:
            raise sqlite3.OperationalError("database is locked")
        commit()

    with monkeypatch.context() as patch:
        patch.setattr(db, "commit", fail_cleanup)
        second = ops.create_backup(db, actor)
    assert second["cleanup_pending"]
    assert (root / "backups" / first["id"]).is_dir()
    assert ops.preview_restore(db, second["id"])["verified"]
    third = ops.create_backup(db, actor)
    assert ids(db) == [third["id"]]
    assert list((root / "backups").iterdir()) == [root / "backups" / third["id"]]


@pytest.mark.parametrize("wal_size", [0, 256])
def test_retention_handles_legacy_sqlite_sidecars_without_discarding_writes(ext_ctx, wal_size):
    db, admin, _, _, _, root = ext_ctx
    actor = principal_for_user(admin)
    first = ops.create_backup(db, actor)
    older = root / "backups" / first["id"]
    (older / "database.sqlite3-wal").write_bytes(b"x" * wal_size)
    (older / "database.sqlite3-shm").write_bytes(b"\0" * 32768)
    second = ops.create_backup(db, actor)
    assert older.exists() == bool(wal_size)
    assert bool(second.get("cleanup_pending")) == bool(wal_size)
