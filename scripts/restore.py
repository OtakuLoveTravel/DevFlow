"""将应用备份离线恢复到独立的新目录或空目录。"""
import os
import sqlite3
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    if len(sys.argv) != 3:
        raise SystemExit("用法：python scripts/restore.py <备份目录> <新空数据目录>")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))
    # Importing the database module initializes its own volume. Never use the
    # operator's configured live volume or the selected restore target for this.
    with TemporaryDirectory(prefix="devflow-restore-") as scratch:
        os.environ["TASK_CENTER_DATA_DIR"] = scratch
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
        os.environ.pop("TASK_CENTER_DATABASE_URL", None)
        from task_center.core.errors import AppError
        from task_center.integrations.operations import restore_backup
        try:
            print(restore_backup(sys.argv[1], sys.argv[2]))
        except AppError as exc:
            raise SystemExit(f"恢复失败。{exc.message}") from None
        except (OSError, sqlite3.Error) as exc:
            raise SystemExit(f"恢复失败。请检查路径、权限、可用空间和备份完整性。{exc}") from None


if __name__ == "__main__":
    main()
