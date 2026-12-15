#!/usr/bin/env python3
"""Read a project-local assignment without accessing Runner credentials or state."""
import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'backend/src'))
from task_center.agent_runner.worker import check_assignment, WorkerStopped


def main():
    if sys.platform == 'win32':
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='只读本地任务与授权检查点，不连接平台')
    parser.add_argument('--assignment', required=True)
    parser.add_argument('--thread', default=os.environ.get('CODEX_THREAD_ID', ''))
    args = parser.parse_args()
    try:
        print(json.dumps(check_assignment(args.assignment, Path.cwd(), args.thread), ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok':False, 'code':str(error) if isinstance(error, WorkerStopped) else type(error).__name__}))
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
