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
    assert manifest['setup_fields']==['account_name','personal_agent_key']
    assert manifest['schedule']['workspace']=='personal_task_directory'
    assert manifest['schedule']['max_parallel_code']==1
    assert manifest['schedule']['status']=='ACTIVE'
    assert manifest['schedule']['scan_interval_seconds']==1800
    skill=c.get('/agent-subscription/SKILL.md');assert skill.status_code==200
    assert hashlib.sha256(skill.content).hexdigest()==manifest['skill_sha256']
    bundle=c.get('/agent-subscription/bundle.zip');assert bundle.status_code==200
    assert hashlib.sha256(bundle.content).hexdigest()==manifest['bundle_sha256']
    names=zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
    assert 'devflow-subscription/runtime/backend/src/task_center/agent_runner/cli_dispatch.py' in names
    assert 'devflow-subscription/runtime/backend/src/task_center/agent_runner/projects.py' in names
    assert 'devflow-subscription/SKILL.md' in names
    assert 'devflow-subscription/runtime/scripts/codex_runner.py' in names
    assert 'devflow-subscription/runtime/scripts/devflow_worker.py' in names
    assert 'devflow-subscription/worker-skill/SKILL.md' in names
    assert 'devflow-subscription/worker-skill/scripts/context.py' in names
    assert 'devflow-subscription/scripts/subscribe.py' in names
    assert all(not any(x in n for x in ['.env','.keys','state.json','config.json']) for n in names)
    assert b'tc_agent_' not in bundle.content


def test_v1_subscription_still_works_without_workbench_or_review_fields(monkeypatch):
    from task_center.main import app
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    base = 'https://tasks.example.org'
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', base)
    client = TestClient(app)
    v1 = client.get('/agent-subscription').json()
    assert v1['schema_version'] == 1
    assert v1['profile_url'] == base + '/api/v1/agent-subscription/profile'
    assert v1['setup_fields'] == ['account_name', 'personal_agent_key']
    plan = v1['schedule']
    assert plan['worker_protocol'] == 'local-files-v1'
    assert plan['rework'] == 'original_or_new_project_thread'
    assert plan['single_controller_thread'] and plan['supervise_interval_seconds'] == 60
    assert v1['task_policy']['human_ai_confirmation_required'] is True
    assert v1['plugin_subscription']['manifest_url'] == base + '/agent-subscription/v2/manifest.json'
    # Keep releases within the previous bootstrap's archive safety limits.
    archive = zipfile.ZipFile(io.BytesIO(client.get('/agent-subscription/bundle.zip').content))
    assert len(archive.infolist()) <= 50
    assert sum(i.file_size for i in archive.infolist()) <= 4194304
    assert 'devflow-subscription/worker-skill/references/delivery-review.md' in archive.namelist()
    assert set(TOOL_SCHEMAS['submit_result']['required']) == {
        'request_id', 'task_id', 'expected_version', 'lease_id', 'summary'}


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


def test_plugin_manifest_downloads_match_public_hashes(monkeypatch, tmp_path):
    import base64
    import json
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    from task_center.main import app
    monkeypatch.setenv('TASK_CENTER_PLUGIN_SIGNING_KEY_FILE', str(tmp_path/'plugins.ed25519'))
    monkeypatch.setenv('TASK_CENTER_PUBLIC_URL', 'https://tasks.example.org')
    client = TestClient(app)
    manifest = client.get('/agent-subscription/v2/manifest.json').json()
    signature = manifest.pop('signature')
    data = base64.b64decode(signature['payload'])
    key = load_der_public_key(base64.b64decode(signature['public_key']))
    key.verify(base64.b64decode(signature['signature']), data)
    assert json.loads(data) == manifest
    assert manifest['schema_version'] == 2
    assert {p['name'] for p in manifest['plugins']} == {'claude.mcpb', 'codex.zip', 'codebuddy.zip', 'codebuddy-ide.zip', 'cursor.zip'}
    for plugin in manifest['plugins']:
        assert '订阅安装' not in plugin['prompt']
        assert '不启用后台执行' in plugin['prompt']
        assert 'SHA-256' in plugin['prompt'] and '拒绝重定向' in plugin['prompt']
        assert plugin['channel'] == ('experimental' if plugin['client'] == 'cursor' else 'stable')
        proof = client.get('/agent-subscription/plugins/' + plugin['client'] + '/signature.json').json()
        assert proof == plugin['signature']
        key.verify(base64.b64decode(proof['signature']), base64.b64decode(proof['payload']))
        path = '/agent-subscription/plugins/' + plugin['name']
        assert plugin['url'] == 'https://tasks.example.org' + path
        response = client.get(path)
        assert response.status_code == 200
        assert hashlib.sha256(response.content).hexdigest() == plugin['sha256']
        assert zipfile.is_zipfile(io.BytesIO(response.content))
    assert client.get('/agent-subscription/plugins/private.json').status_code == 404
    assert client.get('/agent-subscription/plugins/other/signature.json').status_code == 404


def test_independent_instance_uses_separate_cookie_and_skips_scheduler(monkeypatch, mcp_db):
    from task_center import main
    from task_center.core.database import get_db
    monkeypatch.setenv('TASK_CENTER_SESSION_COOKIE', 'devflow_agents_session')
    monkeypatch.setenv('TASK_CENTER_DISABLE_SCHEDULER', '1')
    monkeypatch.setenv('TASK_CENTER_SKIP_MIGRATIONS', '1')
    monkeypatch.setenv('TASK_CENTER_SEED_DEMO', '0')
    monkeypatch.setattr(main, 'init_db', lambda: None)
    monkeypatch.setattr('task_center.seed.initialize_admin', lambda: None)
    monkeypatch.setattr(main, 'initialize_from_environment', lambda: None)
    monkeypatch.setattr(main, 'recover_generation_runs', lambda: None)
    def never_schedule():
        raise AssertionError('isolated service must not start scheduler')
    monkeypatch.setattr(main, 'scheduler_loop', never_schedule)
    def session():
        with mcp_db['factory']() as db:
            yield db
    monkeypatch.setitem(main.app.dependency_overrides, get_db, session)
    with TestClient(main.app) as client:
        login = client.post('/api/v1/auth/login', json={'identifier':'admin@test.local','password':'Admin123!'})
        assert login.status_code == 200
        assert 'devflow_agents_session' in login.cookies and 'tc_session' not in login.cookies
        assert client.get('/api/v1/auth/me').status_code == 200
        token = login.cookies['devflow_agents_session']
        client.cookies.clear()
        client.cookies.set('tc_session', token)
        assert client.get('/api/v1/auth/me').status_code == 401
