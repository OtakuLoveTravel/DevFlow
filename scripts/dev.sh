#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo_dir"
export UV_CACHE_DIR="$repo_dir/.agent-tmp/uv-cache"
export UV_PROJECT_ENVIRONMENT="$repo_dir/.venv"
uv sync --project backend --frozen
npm --prefix frontend ci --cache "$repo_dir/.agent-tmp/npm-cache"
npm --prefix frontend run build
export PYTHONPATH="$repo_dir/backend/src"
if [[ -z "${TASK_CENTER_SEED_DEMO+x}" ]]; then
  TASK_CENTER_SEED_DEMO="$("$repo_dir/.venv/bin/python" -c "from dotenv import dotenv_values; print(dotenv_values('.env').get('TASK_CENTER_SEED_DEMO', '1'))")"
  export TASK_CENTER_SEED_DEMO
fi
exec "$repo_dir/.venv/bin/python" -m uvicorn task_center.main:app --host 127.0.0.1 --port "${PORT:-8000}"
