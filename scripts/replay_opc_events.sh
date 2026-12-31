#!/bin/bash
# 单独重放事件与重启故障。独立数据库、合成设备，禁止后台定时器。
set -euo pipefail
cd "$(dirname "$0")/.."
repo=$PWD
umask 077
mkdir -p .agent-tmp/opc-acceptance
run=$(mktemp -d "$repo/.agent-tmp/opc-acceptance/events.XXXXXXXX")
mkdir -p "$run/data"
export PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$repo"
export TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DATA_DIR="$run/data"
export TASK_CENTER_DATABASE_URL="sqlite:///$run/unused.sqlite"
unset TASK_CENTER_OPC_ENABLED TASK_CENTER_OPC_AUTOMATION TASK_CENTER_SUBMISSION_GATE_FILE
printf '%s\n' "回放记录保存在 $run"
cd backend
"$repo/.venv/bin/python" -m pytest tests/test_opc_events.py -q -p no:cacheprovider --tb=short \
    --basetemp="$run/pytest" 2>&1 | tee "$run/events.log"
