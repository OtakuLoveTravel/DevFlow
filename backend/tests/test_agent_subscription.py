import hashlib
import io
import zipfile
from urllib.parse import quote

from fastapi.testclient import TestClient
from test_mcp import mcp_db


def test_subscription_bundle_hash_does_not_change_with_wall_clock(monkeypatch):
    from task_center.agent_subscription import bundle_bytes
    monkeypatch.setattr(zipfile.time, 'localtime', lambda *_: (2026,12,14,10,0,0,0,0,0))
    first = bundle_bytes()
    monkeypatch.setattr(zipfile.time, 'localtime', lambda *_: (2026,12,14,10,1,0,0,0,0))
    assert bundle_bytes() == first


def test_public_manifest_and_bundle_deploy_without_personal_secrets(monkeypatch):
    from task_center.main import app
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://tasks.example.org')
    c=TestClient(app)
    response=c.get('/agent-subscription');assert response.status_code==200
    manifest=response.json()
    assert manifest['mcp_url']=='https://tasks.example.org/mcp'
    assert manifest['clients']=={'codex':'heartbeat','claude':'local_supervisor','codebuddy':'local_supervisor'}
    assert manifest['schedule']['status']=='ACTIVE'
    assert manifest['schedule']['scan_interval_seconds']==1800
    skill=c.get('/agent-subscription/SKILL.md');assert skill.status_code==200
    assert hashlib.sha256(skill.content).hexdigest()==manifest['skill_sha256']
    bundle=c.get('/agent-subscription/bundle.zip');assert bundle.status_code==200
    assert hashlib.sha256(bundle.content).hexdigest()==manifest['bundle_sha256']
    names=zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
    assert 'devflow-subscription/runtime/backend/src/task_center/agent_runner/cli_dispatch.py' in names
    assert 'devflow-subscription/SKILL.md' in names
    assert 'devflow-subscription/runtime/scripts/codex_runner.py' in names
    assert 'devflow-subscription/runtime/scripts/devflow_worker.py' in names
    assert 'devflow-subscription/worker-skill/SKILL.md' in names
    assert 'devflow-subscription/worker-skill/scripts/context.py' in names
    assert 'devflow-subscription/scripts/subscribe.py' in names
    assert all(not any(x in n for x in ['.env','.keys','state.json','config.json']) for n in names)
    assert b'tc_agent_' not in bundle.content


def test_container_builds_copy_all_runtime_subscription_sources():
    from pathlib import Path
    deploy=Path(__file__).resolve().parents[2]/'deploy'
    for recipe in ('Dockerfile','Dockerfile.prebuilt'):
        sources={path for line in (deploy/recipe).read_text().splitlines()
                 if line.startswith('COPY ') for path in line.split()[1:-1]}
        for name in ('skills/devflow-subscription/','skills/devflow-task-worker/',
                     'scripts/codex_runner.py','scripts/codex_supervisor.py','scripts/devflow_worker.py'):
            assert name in sources, (recipe,name)


def test_profile_uses_key_owner_and_enforces_account_name(mcp_db):
    from task_center.main import app
    c=TestClient(app)
    assert c.get('/api/v1/agent-subscription/profile').status_code==401
    headers={'Authorization':'Bearer '+mcp_db['token'],'X-Agent-Account':quote('成员甲')}
    result=c.get('/api/v1/agent-subscription/profile',headers=headers)
    assert result.status_code==200,result.text
    data=result.json()
    assert data['user_id']=='alice' and data['account_name']=='成员甲'
    assert data['project_ids']==['p1']
    assert [p['id'] for p in data['projects']]==['p1']
    assert 'token' not in data
    bad=c.get('/api/v1/agent-subscription/profile',headers={**headers,'X-Agent-Account':quote('管理员')})
    assert bad.status_code==403 and bad.json()['code']=='ACCOUNT_KEY_MISMATCH'
    missing=c.get('/api/v1/agent-subscription/profile',headers={'Authorization':headers['Authorization']})
    assert missing.status_code==400 and missing.json()['code']=='ACCOUNT_NAME_REQUIRED'


def test_profile_revoked_key_is_rejected(mcp_db):
    from task_center.main import app
    from task_center.entrypoints.mcp.models import AgentCredential
    with mcp_db['factory']() as db:
        db.get(AgentCredential,mcp_db['credential_id']).active=False;db.commit()
    r=TestClient(app).get('/api/v1/agent-subscription/profile',headers={'Authorization':'Bearer '+mcp_db['token'],'X-Agent-Account':quote('成员甲')})
    assert r.status_code==401


def test_bootstrap_script_has_same_origin_verified_entry(monkeypatch):
    from task_center.main import app
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','https://tasks.example.org')
    c=TestClient(app);m=c.get('/agent-subscription').json()
    assert m['bootstrap_url']=='https://tasks.example.org/agent-subscription/subscribe.py'
    response=c.get('/agent-subscription/subscribe.py')
    assert response.status_code==200
    assert hashlib.sha256(response.content).hexdigest()==m['bootstrap_sha256']
