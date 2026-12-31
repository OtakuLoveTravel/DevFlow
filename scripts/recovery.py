"""Verify an offline export against its separately recorded digest and isolate it."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description='将可信恢复点复制至未使用的独立新卷，隔离邮件与执行器。')
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--upgrade', action='store_true', help='只对新卷运行当前版本迁移')
    parser.add_argument('--target-backend',type=Path,help='核对待接管程序的 backend 目录，缺省使用当前程序')
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend/src'))
    with TemporaryDirectory(prefix='devflow-check-') as scratch:
        os.environ['TASK_CENTER_DATA_DIR'] = scratch
        os.environ['PYTHON_DOTENV_DISABLED'] = '1'
        os.environ.pop('TASK_CENTER_DATABASE_URL', None)
        from task_center.core.errors import AppError
        from task_center.recovery import restore
        try:
            result = restore(args.source, args.target, args.upgrade, args.manifest_sha256,
                             target_backend=args.target_backend)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except AppError as exc:
            parser.exit(1, exc.message + '\n')
        except (ValueError, OSError, sqlite3.Error):
            parser.exit(1, '恢复失败，请核对版本、空间、文件权限和备份完整性。\n')


if __name__ == '__main__':
    main()
