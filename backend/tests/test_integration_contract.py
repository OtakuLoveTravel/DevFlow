"""仅使用临时合成用户与凭证。"""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import JSONResponse
import pytest
from sqlalchemy import create_engine, inspect

from task_center import api, feature01
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential
from task_center.entrypoints.mcp.service import dispatch, load_extensions
from test_mcp import mcp_db, published_task
from test_plugin_pairing import login

BASE = '/api/v1/integrations'


@pytest.fixture(scope='module', autouse=True)
def register_models():
    load_extensions()


@pytest.fixture
def browser(mcp_db):
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(feature01.router)

    @app.exception_handler(AppError)
    async def handle(request, exc):
        return JSONResponse({'code': exc.code}, status_code=exc.status)

    with TestClient(app) as client:
        yield client


def test_pull_and_replay(browser, mcp_db):
    config = dict(credential_id=mcp_db['credential_id'], project_id='p1')
    headers = login(browser)
    assert browser.post(BASE, json=config).status_code == 403
    assert browser.post(BASE, headers=headers, json={**config, 'organization_id': 'other'}).status_code == 422
    assert browser.post(BASE, headers=headers, json={**config, 'project_id': 'p2'}).status_code == 403
    sub = browser.post(BASE, headers=headers, json=config).raise_for_status().json()
    assert browser.post(BASE, headers=headers, json=config).json() == sub
    task = published_task(mcp_db)
    url = BASE + '/' + sub['id'] + '/events'
    auth = {'Authorization': 'Bearer ' + mcp_db['token']}
    assert browser.get(url).status_code == 401
    events = browser.get(url, headers=auth).raise_for_status().json()['items']
    assert events and all(e['task_id'] == task['id'] and 'details' not in e for e in events)
    assert browser.get(url, headers=auth).json()['items'] == events
    for event in events:
        for _ in range(2):
            assert browser.post(url + '/' + event['id'] + '/ack', headers=auth).json() == {'ok': True}
    assert browser.get(url, headers=auth).json()['items'] == []
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).project_ids = []
        db.commit()
    assert browser.get(url, headers=auth).status_code == 403
    assert browser.post(url + '/' + events[0]['id'] + '/ack', headers=auth).status_code == 403
    assert browser.delete(BASE + '/' + sub['id'], headers=headers).status_code == 200
    assert browser.get(url, headers=auth).status_code == 404


def test_extension_permissions_idempotency_and_discovery(mcp_db):
    from task_center.entrypoints.mcp.service import issue_credential

    def issue(scopes):
        with mcp_db['factory']() as db:
            return issue_credential(db, mcp_db['alice'], dict(
                name='test', user_id='alice', project_ids=['p1'], scopes=scopes))['token']

    scopes = ['tasks:read', 'workbench:read']
    token = issue(scopes)
    caps = dispatch(token, 'get_integration_capabilities', {})['data']
    assert 'get_workbench' in caps['tools'] and 'capture_work' not in caps['tools']
    args = {'request_id': 'once', 'text': '合成速记'}
    with pytest.raises(AppError, match='授权'):
        dispatch(token, 'capture_work', args)
    with pytest.raises(AppError) as invalid:
        dispatch(token, 'get_integration_capabilities', {'unknown': True})
    assert invalid.value.code == 'VALIDATION_ERROR'
    writer = issue(scopes + ['tasks:create'])
    first = dispatch(writer, 'capture_work', args)
    assert dispatch(writer, 'capture_work', args) == first
    with pytest.raises(AppError) as conflict:
        dispatch(writer, 'capture_work', {**args, 'text': '不同内容'})
    assert conflict.value.code == 'IDEMPOTENCY_KEY_REUSED'


def test_subscription_is_not_portable_between_instances(browser, mcp_db, monkeypatch):
    from sqlalchemy.orm import sessionmaker
    from task_center.core import database
    headers = login(browser)
    sub = browser.post(BASE, headers=headers, json=dict(
        credential_id=mcp_db['credential_id'], project_id='p1')).json()
    url = BASE + '/' + sub['id'] + '/events'
    auth = {'Authorization': 'Bearer ' + mcp_db['token']}
    assert browser.get(url, headers=auth).status_code == 200
    other = create_engine('sqlite:///' + str(mcp_db['tmp_path'] / 'other.sqlite'))
    try:
        database.Base.metadata.create_all(other)
        monkeypatch.setattr(database, 'SessionLocal', sessionmaker(bind=other))
        assert browser.get(url, headers=auth).status_code == 401
        assert browser.get(BASE).status_code == 401
    finally:
        other.dispose()


def test_adapter_retries_lost_confirmation(browser, mcp_db):
    import sqlite3
    from scripts.devflow_events import consume
    sub = browser.post(BASE, headers=login(browser), json=dict(
        credential_id=mcp_db['credential_id'], project_id='p1')).json()
    published_task(mcp_db)
    auth = {'Authorization': 'Bearer ' + mcp_db['token']}
    fail = True

    def request(method, path):
        if method == 'POST' and fail:
            raise TimeoutError
        return browser.request(method, path, headers=auth).raise_for_status().json()

    with sqlite3.connect(':memory:') as inbox:
        with pytest.raises(TimeoutError):
            consume(inbox, request, sub['id'])
        fail = False
        count = consume(inbox, request, sub['id'])
        assert count > 0 and count == inbox.execute('SELECT COUNT(*) FROM inbox').fetchone()[0]
        assert consume(inbox, request, sub['id']) == 0


def test_registry_complete_and_strict():
    from importlib import import_module
    from task_center.entrypoints.mcp.service import EXTENSIONS, TOOL_SCOPE, WRITE_TOOLS
    from task_center.entrypoints.mcp.tools import TOOL_SCHEMAS
    for number in range(1, 7):
        module = import_module(f'task_center.feature{number:02d}')
        assert module.MCP_SCHEMAS
        for name in module.MCP_SCHEMAS:
            assert EXTENSIONS[name] is module
            assert TOOL_SCOPE[name] == module.MCP_SCOPES[name]
            assert TOOL_SCHEMAS[name]['additionalProperties'] is False
            assert (name in WRITE_TOOLS) == (name in module.MCP_WRITES)
            if name in WRITE_TOOLS:
                assert 'request_id' in TOOL_SCHEMAS[name]['required']


def test_subscription_migration(tmp_path):
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root/'alembic.ini'))
    url = f"sqlite:///{tmp_path/'migration.sqlite'}"
    cfg.set_main_option('script_location', str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url', url)
    command.upgrade(cfg, '0030')
    engine = create_engine(url)
    try:
        names = {'integration_subscriptions', 'integration_receipts'}
        command.upgrade(cfg, '0031')
        assert names <= set(inspect(engine).get_table_names())
        command.downgrade(cfg, '0030')
        assert names.isdisjoint(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_manifest_and_credential_isolation(browser, mcp_db):
    from task_center.entrypoints.mcp.service import issue_credential
    manifest = browser.get(BASE+'/manifest').json()
    assert manifest['protocols'] == ['2025-11-25', '2026-07-28']
    assert len(manifest['clients']) == 5 and manifest['deprecated'] == []
    headers = login(browser)
    sub = browser.post(BASE, headers=headers, json=dict(
        credential_id=mcp_db['credential_id'], project_id='p1')).json()
    url = BASE + '/' + sub['id'] + '/events'
    with mcp_db['factory']() as db:
        token = issue_credential(db, mcp_db['alice'], dict(
            name='Other', user_id='alice', project_ids=['p1'], scopes=['tasks:read']))['token']
    assert browser.get(url, headers={'Authorization':'Bearer '+token}).status_code == 404
    other = login(browser, 'bob')
    assert browser.get(BASE).json()['subscriptions'] == []
    assert browser.delete(BASE+'/'+sub['id'], headers=other).status_code == 200
    auth = {'Authorization':'Bearer '+mcp_db['token']}
    assert browser.get(url, headers=auth).status_code == 200
    with mcp_db['factory']() as db:
        db.get(AgentCredential, mcp_db['credential_id']).active = False
        db.commit()
    assert browser.get(url, headers=auth).status_code == 401
