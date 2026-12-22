from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from sqlalchemy import select
from test_mcp import mcp_db,published_task
from test_api import api_ctx
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.models import AgentCredential,TaskLease
from task_center.entrypoints.mcp.service import issue_credential,authenticate,credential_public,dispatch
from task_center.entrypoints.mcp.api import rotate_credential,revoke_credential
from task_center.models import User,ProjectMember


def permanent(ctx,**extra):
    with ctx['factory']() as db:
        return issue_credential(db,ctx['admin'],dict(name='长期使用',user_id='alice',project_ids=['p1'],scopes=['tasks:read','tasks:claim','tasks:write','files:write','worklogs:write'],permanent=True,**extra))


def test_permanent_issue_public_hash_only_and_future_authentication(mcp_db,monkeypatch):
    value=permanent(mcp_db)
    assert value['permanent'] is True and value['expires_at'] is None
    with mcp_db['factory']() as db:
        stored=db.get(AgentCredential,value['id']);assert stored.token_hash!=value['token']
        assert 'token' not in credential_public(stored) and 'token_hash' not in credential_public(stored)
    import task_center.entrypoints.mcp.service as service
    class Future(datetime):
        @classmethod
        def now(cls,tz=None):return datetime(2099,1,1,tzinfo=timezone.utc)
    monkeypatch.setattr(service,'datetime',Future)
    with mcp_db['factory']() as db:
        assert authenticate(db,value['token'])[0].id==value['id']
        with pytest.raises(AppError) as err:authenticate(db,mcp_db['token'])
        assert err.value.code=='CREDENTIAL_EXPIRED'


def test_finite_default_rotation_preserves_expiration_and_mode_can_change(mcp_db):
    with mcp_db['factory']() as db:
        finite=db.get(AgentCredential,mcp_db['credential_id']);old=finite.expires_at
        assert credential_public(finite)['permanent'] is False
        rotated=rotate_credential(finite.id,{},db,mcp_db['admin']);assert rotated['expires_at']==old
        always=rotate_credential(finite.id,{'permanent':True},db,mcp_db['admin']);assert always['permanent'] and always['expires_at'] is None
        again=rotate_credential(finite.id,{},db,mcp_db['admin']);assert again['permanent'] and again['expires_at'] is None
        with pytest.raises(AppError):authenticate(db,always['token'])
        assert authenticate(db,again['token'])[0].id==finite.id
        limited=rotate_credential(finite.id,{'permanent':False,'expires_in_days':3},db,mcp_db['admin'])
        assert not limited['permanent'] and limited['expires_at']
        assert 2.99<=(datetime.fromisoformat(limited['expires_at'])-datetime.now(timezone.utc)).total_seconds()/86400<=3


@pytest.mark.parametrize('data',[{'permanent':'true'},{'permanent':1},{'permanent':None},{'permanent':True,'expires_in_days':7},{'permanent':False,'expires_in_days':0},{'expires_in_days':True}])
def test_invalid_or_ambiguous_expiry_configuration_rejected(mcp_db,data):
    with mcp_db['factory']() as db:
        args=dict(name='无效配置',user_id='alice',project_ids=['p1'],scopes=['tasks:read'],**data)
        with pytest.raises(AppError) as err:issue_credential(db,mcp_db['admin'],args)
        assert err.value.code=='VALIDATION_ERROR'


def test_permanent_revocation_and_password_change_still_immediate_when_login_disabled(mcp_db):
    value=permanent(mcp_db)
    with mcp_db['factory']() as db:
        user=db.get(User,'alice');user.active=False;db.commit()
        assert authenticate(db,value['token'])[1].project_ids==['p1']
        user.must_change_password=True;db.commit()
        with pytest.raises(AppError) as err:authenticate(db,value['token'])
        assert err.value.code=='PASSWORD_CHANGE_REQUIRED'
        user.must_change_password=False;db.commit()
        revoke_credential(value['id'],db,mcp_db['admin'])
        with pytest.raises(AppError):authenticate(db,value['token'])


@pytest.mark.parametrize('uid', ['admin', 'alice'])
def test_disabling_issuer_or_member_login_preserves_issued_credential_and_lease(mcp_db, uid):
    from task_center.api import patch_user
    from task_center.core.security import principal_for_user

    task = published_task(mcp_db)
    token = mcp_db['token']
    claim = dispatch(token, 'claim_task', {
        'request_id': 'claim-before-disable', 'task_id': task['id'], 'expected_version': task['version'],
    })['data']
    with mcp_db['factory']() as db:
        other = db.get(User, 'bob')
        other.role = 'admin'
        db.commit()
        patch_user(uid, {'active': False}, principal_for_user(other), db)
    assert dispatch(token, 'get_task', {'task_id': task['id']})['data']['id'] == task['id']
    renewed = dispatch(token, 'renew_claim', {
        'request_id': 'renew-after-disable', 'task_id': task['id'],
        'lease_id': claim['lease_id'], 'lease_version': claim['lease_version'],
    })
    assert renewed['data']['lease_version'] == 2
    with mcp_db['factory']() as db:
        db.query(ProjectMember).filter_by(user_id='alice', project_id='p1').delete()
        db.commit()
    with pytest.raises(AppError) as err:
        dispatch(token, 'get_task', {'task_id': task['id']})
    assert err.value.code == 'NOT_FOUND'


def test_stored_lease_follows_member_authority_not_login_flag(mcp_db):
    from task_center.entrypoints.mcp.service import lease_is_current
    from task_center.models import Task

    task = published_task(mcp_db)
    claim = dispatch(mcp_db['token'], 'claim_task', {
        'request_id': 'lease-check', 'task_id': task['id'], 'expected_version': task['version'],
    })['data']
    with mcp_db['factory']() as db:
        lease = db.get(TaskLease, claim['lease_id'])
        current = db.get(Task, task['id'])
        user = db.get(User, 'alice')
        user.active = False
        db.commit()
        assert lease_is_current(db, lease, current)
        user.must_change_password = True
        db.commit()
        assert not lease_is_current(db, lease, current)
        user.must_change_password = False
        user.role = 'viewer'
        db.commit()
        assert not lease_is_current(db, lease, current)


def test_explicit_source_grant_survives_issuer_login_disable_but_not_role_loss(mcp_db):
    from task_center.models import File

    with mcp_db['factory']() as db:
        db.add(File(id='source', kind='source', filename='brief.txt', storage_key='fixture',
                    sha256='a', size=5, shared=False, sensitive=True, created_by='admin',
                    text='brief', parse_status='ready', ready=True))
        db.commit()
        credential = issue_credential(db, mcp_db['admin'], {
            'name': '来源读取', 'user_id': 'alice', 'project_ids': ['p1'],
            'scopes': ['files:read'], 'source_file_ids': ['source'],
        })
        db.get(User, 'admin').active = False
        db.commit()
    assert dispatch(credential['token'], 'get_file_text', {'file_id': 'source'})['data']['text'] == 'brief'
    with mcp_db['factory']() as db:
        db.get(User, 'admin').role = 'member'
        db.commit()
    with pytest.raises(AppError) as err:
        dispatch(credential['token'], 'get_file_text', {'file_id': 'source'})
    assert err.value.code == 'NOT_FOUND'


def test_permanent_project_removal_and_issuer_revocation_remain_enforced(mcp_db):
    value=permanent(mcp_db);task=published_task(mcp_db)
    assert dispatch(value['token'],'get_task',{'task_id':task['id']})['data']['id']==task['id']
    with mcp_db['factory']() as db:
        db.query(ProjectMember).filter_by(user_id='alice',project_id='p1').delete();db.commit()
    with pytest.raises(AppError):dispatch(value['token'],'get_task',{'task_id':task['id']})
    with mcp_db['factory']() as db:
        db.add(ProjectMember(user_id='alice',project_id='p1'));issuer=db.get(User,'admin');issuer.role='member';db.query(ProjectMember).filter_by(user_id='admin',project_id='p1').delete();db.commit()
    with pytest.raises(AppError):dispatch(value['token'],'get_task',{'task_id':task['id']})


def test_permanent_credential_does_not_make_execution_lease_permanent(mcp_db):
    value=permanent(mcp_db);task=published_task(mcp_db)
    claim=dispatch(value['token'],'claim_task',{'request_id':'permanent-claim','task_id':task['id'],'expected_version':task['version']})['data']
    with mcp_db['factory']() as db:
        lease=db.get(TaskLease,claim['lease_id']);assert lease.expires_at is not None
        lease.expires_at='2000-01-01T00:00:00+00:00';db.commit()
    with pytest.raises(AppError) as err:
        dispatch(value['token'],'update_progress',{'request_id':'expired-lease','task_id':task['id'],'lease_id':claim['lease_id'],'expected_version':claim['version'],'progress':50})
    assert err.value.code=='LEASE_EXPIRED'


def test_nullable_expiry_migration_preserves_legacy_expired_value(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine,inspect
    root=Path(__file__).resolve().parents[1];cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/expiry.sqlite3')
    command.upgrade(cfg,'0013');engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    with engine.begin() as c:
        c.exec_driver_sql("INSERT INTO users(id,email,name,password_hash,role,active) VALUES ('kept','kept@test','保留','hash','member',1)")
        c.exec_driver_sql("INSERT INTO agent_credentials(id,name,user_id,token_hash,project_ids,scopes,task_types,source_file_ids,active,expires_at,created_by,created_at) VALUES ('old','原令牌','kept','hash','[]','[]','[]','[]',1,'2000-01-01T00:00:00+00:00','kept','2026-12-11T00:00:00+00:00')")
    command.upgrade(cfg,'head')
    with engine.connect() as c:
        assert c.exec_driver_sql("SELECT expires_at FROM agent_credentials WHERE id='old'").scalar()=='2000-01-01T00:00:00+00:00'
        assert next(r for r in inspect(c).get_columns('agent_credentials') if r['name']=='expires_at')['nullable']
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize('protocol',['modern','legacy'])
async def test_official_sdk_permanent_initialization_tools_tasks_and_revoke(mcp_db,protocol):
    import httpx2
    from fastapi import FastAPI
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from task_center.entrypoints.mcp.server import create_mcp_app
    value=permanent(mcp_db);task=published_task(mcp_db)
    mcp_app=create_mcp_app();app=FastAPI();app.mount('/mcp',mcp_app)
    async with mcp_app.session_manager.run():
        async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app),headers={'Authorization':f"Bearer {value['token']}"},follow_redirects=True) as http:
            async with streamable_http_client('http://testserver/mcp/',http_client=http) as streams:
                async with ClientSession(*streams) as client:
                    await (client.discover() if protocol=='modern' else client.initialize())
                    assert client.protocol_version==('2026-07-28' if protocol=='modern' else '2025-11-25')
                    tools=await client.list_tools();assert 'list_my_tasks' in {tool.name for tool in tools.tools}
                    listed=await client.call_tool('list_my_tasks',{})
                    assert not listed.is_error and [t['id'] for t in listed.structured_content['data']['items']]==[task['id']]
                    with mcp_db['factory']() as db:revoke_credential(value['id'],db,mcp_db['admin'])
                    denied=await http.post('http://testserver/mcp/',json={'jsonrpc':'2.0','id':99,'method':'tools/call','params':{'name':'list_my_tasks','arguments':{}}})
                    assert denied.status_code==401 and denied.json()['code']=='UNAUTHENTICATED'


def test_permanent_upload_ticket_still_expires_independently(mcp_db):
    from task_center.entrypoints.mcp.models import AgentUpload
    value=permanent(mcp_db);task=published_task(mcp_db)
    claim=dispatch(value['token'],'claim_task',{'request_id':'upload-permanent-claim','task_id':task['id'],'expected_version':task['version']})['data']
    ticket=dispatch(value['token'],'prepare_upload',{'request_id':'upload-permanent-ticket','task_id':task['id'],'lease_id':claim['lease_id'],'filename':'result.txt','size':1,'sha256':'0'*64,'content_type':'text/plain'})['data']
    with mcp_db['factory']() as db:
        upload=db.get(AgentUpload,ticket['upload_id']);assert upload.expires_at is not None
        upload.expires_at='2000-01-01T00:00:00+00:00';db.commit()
    with pytest.raises(AppError) as err:dispatch(value['token'],'complete_upload',{'request_id':'upload-expired','upload_id':ticket['upload_id'],'lease_id':claim['lease_id']})
    assert err.value.code=='LEASE_EXPIRED'


def test_permanent_http_create_list_rotate_and_revoke_preserve_one_time_secret(api_ctx):
    client,login,_,_=api_ctx;login('admin')
    body=dict(name='HTTP永久',user_id='alice',project_ids=['project'],scopes=['tasks:read'],permanent=True)
    created=client.post('/api/v1/agent-credentials',json=body);assert created.status_code==200,created.text
    credential=created.json();assert credential['permanent'] and credential['expires_at'] is None and credential['token']
    listed=client.get('/api/v1/agent-credentials');assert listed.status_code==200
    assert listed.json()[0]['permanent'] and 'token' not in listed.json()[0]
    rotated=client.post('/api/v1/agent-credentials/'+credential['id']+'/rotate',json={});assert rotated.status_code==200
    assert rotated.json()['permanent'] and rotated.json()['token']!=credential['token']
    assert client.delete('/api/v1/agent-credentials/'+credential['id']).status_code==200
    assert client.post('/api/v1/agent-credentials/'+credential['id']+'/rotate',json={}).status_code==400


def test_0014_batch_upgrade_keeps_nonempty_foreign_key_dependents(tmp_path):
    """验证有真实租约/幂等/上传及额外审计FK时重建凭证表，不依赖空活动库。"""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine,event,inspect
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import sessionmaker
    from task_center.models import User,Team,AuditEvent
    from task_center.entrypoints.mcp.models import TaskLease,IdempotencyRecord,AgentUpload
    root=Path(__file__).resolve().parents[1];cfg=Config(str(root/'alembic.ini'))
    cfg.set_main_option('script_location',str(root/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{tmp_path}/dependency-upgrade.sqlite3')
    command.upgrade(cfg,'0013')
    engine=create_engine(cfg.get_main_option('sqlalchemy.url'))
    @event.listens_for(engine,'connect')
    def checked_seed(connection,_):connection.execute('PRAGMA foreign_keys=ON')
    with sessionmaker(engine)() as db:
        # 0013 的 users 尚无 locale，按历史结构插入。
        db.connection().exec_driver_sql("INSERT INTO users (id,email,name,password_hash,role,active) VALUES ('kept-user','kept@test','保留用户','hash','member',1)")
        db.add(Team(id='kept-team',name='保留团队',manager_id='kept-user'));db.flush()
        # 旧版项目和任务没有后续迁移新增的字段，按 0013 的列写入测试数据。
        db.connection().exec_driver_sql("INSERT INTO projects (id,name,status) VALUES ('kept-project','保留项目','active')")
        db.connection().exec_driver_sql("INSERT INTO tasks (id,number,title,project_id,owner_team_id,assignee_id,created_by,status) VALUES ('kept-task','KEEP-1','保留任务','kept-project','kept-team','kept-user','kept-user','in_progress')")
        # 0013 的凭证尚无 all_projects 等新列。保留旧客户端的权限，验证历史引用不受影响。
        db.connection().exec_driver_sql("""
            INSERT INTO agent_credentials(id,name,user_id,token_hash,project_ids,scopes,task_types,source_file_ids,
                                          active,expires_at,created_by,created_at)
            VALUES ('kept-credential','原有限令牌','kept-user','kept-hash','["kept-project"]',
                    '["tasks:read","worklogs:write"]','[]','[]',1,'2000-01-01T00:00:00+00:00',
                    'kept-user','2026-12-11T00:00:00+00:00')
        """)
        db.add(TaskLease(id='kept-lease',task_id='kept-task',credential_id='kept-credential',assignee_id='kept-user',active=True,expires_at='2026-12-31T00:00:00+00:00'))
        db.add(IdempotencyRecord(id='kept-replay',credential_id='kept-credential',tool='claim_task',request_id='original-request',parameter_hash='original-parameter-hash',result={'task_id':'kept-task','note':'原请求必须保留'}))
        db.add(AgentUpload(id='kept-upload',credential_id='kept-credential',task_id='kept-task',lease_id='kept-lease',filename='原产出.txt',size=1,sha256='0'*64,content_type='text/plain',expires_at='2026-12-31T00:00:00+00:00'))
        db.add(AuditEvent(id='kept-audit',actor_id='kept-user',action='agent.credential.create',details={'credential_id':'kept-credential'}));db.commit()
    tables=['agent_credentials','task_leases','idempotency_records','agent_uploads','audit_events','token_audit']
    with engine.begin() as c:
        assert c.exec_driver_sql('PRAGMA foreign_keys').scalar()==1
        # 生产审计使用通用AuditEvent；附加FK审计表也必须不被批量重建损坏。
        c.exec_driver_sql('CREATE TABLE token_audit (id TEXT PRIMARY KEY,credential_id TEXT NOT NULL REFERENCES agent_credentials(id),note TEXT NOT NULL)')
        c.exec_driver_sql("INSERT INTO token_audit VALUES ('kept-token-audit','kept-credential','原审计引用')")
        before={name:[dict(r) for r in c.exec_driver_sql('SELECT * FROM '+name+' ORDER BY id').mappings()] for name in tables}
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
    drop_foreign_keys=[]
    def watch_drop(connection,cursor,statement,parameters,context,executemany):
        if statement.strip().upper()=='DROP TABLE AGENT_CREDENTIALS':
            drop_foreign_keys.append(connection.connection.driver_connection.execute('PRAGMA foreign_keys').fetchone()[0])
    event.listen(Engine,'before_cursor_execute',watch_drop)
    try:command.upgrade(cfg,'0015')
    finally:event.remove(Engine,'before_cursor_execute',watch_drop)
    assert drop_foreign_keys==[0] # env.py独立迁移连接未套用运行引擎的FK ON事件
    engine.dispose()
    with engine.connect() as c:
        assert c.exec_driver_sql('PRAGMA foreign_keys').scalar()==1
        assert c.exec_driver_sql('SELECT version_num FROM alembic_version').scalar()=='0015'
        after={name:[dict(r) for r in c.exec_driver_sql('SELECT * FROM '+name+' ORDER BY id').mappings()] for name in tables}
        assert after==before
        assert next(col for col in inspect(c).get_columns('agent_credentials') if col['name']=='expires_at')['nullable']
        assert c.exec_driver_sql('PRAGMA foreign_key_check').all()==[]
        assert c.exec_driver_sql('PRAGMA integrity_check').scalar()=='ok'
    engine.dispose()
