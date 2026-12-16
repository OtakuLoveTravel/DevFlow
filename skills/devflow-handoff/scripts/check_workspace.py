"""本机只读检查。只输出稳定状态码，不打印路径、远程地址或变更明细。"""
import argparse
import json
import re
import subprocess


def git(*args):
    return subprocess.run(['git', '--no-optional-locks', *args], check=True,
                          capture_output=True, timeout=15).stdout.decode().strip()


def check(branch, commit):
    if not re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', commit):
        return 'INVALID_COMMIT'
    try:
        if git('branch', '--show-current') != branch or not branch:
            return 'BRANCH_MISMATCH'
        if git('status', '--porcelain', '--untracked-files=all', '--ignore-submodules=none'):
            return 'WORKSPACE_DIRTY'
        if git('rev-parse', 'HEAD') != commit:
            return 'COMMIT_MISMATCH'
        if git('rev-parse', '--symbolic-full-name', '@{upstream}') != 'refs/remotes/origin/' + branch:
            return 'UPSTREAM_MISMATCH'
        if git('rev-parse', '@{upstream}') != commit:
            return 'NOT_SYNCED'
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return 'GIT_CHECK_FAILED'
    return 'LOCAL_CHECK_PASSED'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--branch', required=True)
    parser.add_argument('--commit', required=True)
    args = parser.parse_args()
    code = check(args.branch, args.commit)
    print(json.dumps({'code': code}))
    raise SystemExit(0 if code == 'LOCAL_CHECK_PASSED' else 1)
