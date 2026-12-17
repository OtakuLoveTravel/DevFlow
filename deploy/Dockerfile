FROM --platform=$BUILDPLATFORM node:22-alpine AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS python-build
WORKDIR /app
RUN python -m venv /app/.venv
COPY backend/requirements.lock /tmp/requirements.lock
RUN /app/.venv/bin/pip install --no-cache-dir -r /tmp/requirements.lock

FROM python:3.13-slim
RUN groupadd --gid 10001 taskcenter && useradd --uid 10001 --gid 10001 --create-home taskcenter && mkdir -p /data && chown taskcenter:taskcenter /data
WORKDIR /app
COPY --from=python-build /app/.venv /app/.venv
COPY backend/alembic.ini backend/requirements.lock backend/pyproject.toml /app/backend/
COPY backend/src/ /app/backend/src/
COPY backend/migrations/ /app/backend/migrations/
COPY plugins/ /app/plugins/
COPY skills/devflow-subscription/ /app/skills/devflow-subscription/
COPY skills/devflow-task-worker/ /app/skills/devflow-task-worker/
COPY scripts/codex_runner.py scripts/codex_supervisor.py scripts/devflow_worker.py scripts/restore.py scripts/recovery.py /app/scripts/
COPY --from=web /build/frontend/dist /app/backend/src/task_center/static
ENV PYTHONPATH=/app/backend/src PATH=/app/.venv/bin:$PATH TASK_CENTER_DATA_DIR=/data PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/ready')"
CMD ["python","-m","uvicorn","task_center.production:app","--host","0.0.0.0","--port","8000","--workers","1","--limit-concurrency","600","--backlog","500","--timeout-keep-alive","2"]
