"""授权详情直接可读，列表/密文存储/人工修改仍隔离。"""
import json
from cryptography.fernet import Fernet
from sqlalchemy import select
from test_api import api_ctx
from task_center.models import Customer, ProjectCustomer, ProjectMember, AuditEvent
from task_center.deployment_models import Deployment
from task_center.deployments import encrypt, decrypt


def setup(c, login, factory, monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    with factory() as db:
        db.add(Customer(id='display-customer',name='展示客户'));db.flush();db.add(ProjectCustomer(project_id='project',customer_id='display-customer'));db.commit()
    login('admin')
    result=c.post('/api/v1/deployments',json={'project_id':'project','customer_id':'display-customer','name':'可读实施','implementation_owner_ids':['alice'],'server_password':'server-secret-display','database_password':'database-secret-display','server_ip':'192.0.2.4','server_username':'root','deploy_directory':'/opt/app'})
    assert result.status_code==200
    return result.json()


def test_authorized_detail_displays_passwords_without_separate_reveal(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    login('alice');result=c.get('/api/v1/deployments/'+row['id']);assert result.status_code==200
    data=result.json();assert data['server_password']=='server-secret-display' and data['database_password']=='database-secret-display'
    assert data['deploy_directory']=='/opt/app'
    assert 'server_password' not in c.get('/api/v1/deployments').json()[0]
    login('bob')
    summary=c.get('/api/v1/deployments/'+row['id']).json()
    assert summary['can_edit'] is False and 'server_password' not in summary and 'database_password' not in summary
    with factory() as db:
        db.scalar(select(ProjectMember).where(ProjectMember.project_id=='project',ProjectMember.user_id=='admin')).role='member';db.commit()
    login('admin')
    assert c.get('/api/v1/deployments/'+row['id']).json()==summary
    with factory() as db:
        events=list(db.scalars(select(AuditEvent).where(AuditEvent.action=='deployment.detail')))
        assert events and 'server-secret-display' not in str([e.details for e in events])


def test_imported_redacted_fields_restore_only_in_authorized_detail(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    with factory() as db:
        stored=db.get(Deployment,row['id']);stored.deploy_directory='/opt/[凭据已隐藏]';stored.restart_instructions='restart [凭据已隐藏]';stored.source_reference={'redacted_fields':['deploy_directory','restart_instructions']};stored.source_secret=encrypt(json.dumps({'parsed_fields':{'deploy_directory':'/opt/server-secret-display','restart_instructions':'restart server-secret-display'},'original_document':{'content':'NEVER_RETURN_FULL_ARCHIVE'}}));db.commit()
    result=c.get('/api/v1/deployments/'+row['id']).json()
    assert result['deploy_directory']=='/opt/server-secret-display' and result['restart_instructions']=='restart server-secret-display'
    assert 'NEVER_RETURN_FULL_ARCHIVE' not in str(result)
    assert c.get('/api/v1/deployments').json()[0]['deploy_directory']=='/opt/[凭据已隐藏]'
    changed=c.patch('/api/v1/deployments/'+row['id'],json={'expected_version':row['version'],'deploy_directory':'/opt/new-app'})
    assert changed.status_code==200
    assert c.get('/api/v1/deployments/'+row['id']).json()['deploy_directory']=='/opt/new-app'


def test_sensitive_manual_update_stays_encrypted_and_survives_next_detail(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    path='/api/v1/deployments/'+row['id']
    assert c.patch(path,json={'expected_version':row['version'],'restart_instructions':'restart using server-secret-display'}).status_code==200
    assert c.get(path).json()['restart_instructions']=='restart using server-secret-display'
    assert 'server-secret-display' not in str(c.get('/api/v1/deployments').json())
    with factory() as db:
        stored=db.get(Deployment,row['id']);assert 'server-secret-display' not in stored.restart_instructions
        assert 'restart using server-secret-display' in decrypt(stored.source_secret)


def test_agent_denied_and_revoked_owner_falls_back_to_member_summary(api_ctx,monkeypatch):
    import pytest
    from task_center.deployments import DeploymentService
    from task_center.core.security import Principal
    from task_center.core.errors import AppError
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    with factory() as db:
        with pytest.raises(AppError) as denied:DeploymentService(db,Principal(id='admin',name='管理员',role='admin',agent_id='agent')).detail(row['id'])
        assert denied.value.code=='NOT_FOUND'
        stored=db.get(Deployment,row['id'])
        stored.implementation_owner_ids=[]
        stored.server_secret=stored.source_secret='cannot-decrypt'
        stored.notes='private'
        db.commit()
    login('alice')
    path='/api/v1/deployments/'+row['id']
    summary=c.get(path).json()
    assert summary['can_edit'] is False and 'server_password' not in summary and 'notes' not in summary
    assert c.post(path+'/reveal',json={'kind':'server'}).status_code==403
    assert c.patch(path,json={'expected_version':row['version'],'name':'修改'}).status_code==403


def test_explicit_placeholder_edit_never_restores_old_import_value(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    with factory() as db:
        stored=db.get(Deployment,row['id']);stored.source_reference={'redacted_fields':['deploy_directory']};stored.source_secret=encrypt(json.dumps({'parsed_fields':{'deploy_directory':'/opt/original-secret'}}));db.commit()
    path='/api/v1/deployments/'+row['id']
    assert c.patch(path,json={'expected_version':row['version'],'deploy_directory':'/opt/[凭据已隐藏]'}).status_code==200
    assert c.get(path).json()['deploy_directory']=='/opt/[凭据已隐藏]'


def test_text_source_operations_can_be_read_without_old_mask(api_ctx,monkeypatch):
    c,login,factory,_=api_ctx;row=setup(c,login,factory,monkeypatch)
    with factory() as db:
        stored=db.get(Deployment,row['id']);stored.restart_instructions='restart [凭据见加密源文档]';stored.source_secret=encrypt(json.dumps({'lines':['服务器账号密码：root:server-secret-display','重启：restart server-secret-display']}));db.commit()
    assert c.get('/api/v1/deployments/'+row['id']).json()['restart_instructions']=='restart server-secret-display'
