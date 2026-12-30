import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from test_api import api_ctx
from task_center.models import ProjectMember,User

def grant_implementation(factory):
    from task_center.models import Customer,ProjectCustomer
    with factory() as db:
        db.add(Customer(id='impl-customer',name='实施客户'));db.flush();db.add(ProjectCustomer(project_id='project',customer_id='impl-customer'));db.commit()
    payload.implementation=True

def payload(**extra):
    return {**({'customer_id':'impl-customer','implementation_owner_ids':['alice']} if getattr(payload,'implementation',False) else {}),'project_id':'project','name':'生产部署','environment':'production','server_ip':'192.0.2.10','server_username':'deployer','server_password':'server-secret-value','database_address':'192.0.2.20:5432','database_username':'dbuser','database_password':'database-secret-value','database_schema':'app','deploy_directory':'/opt/app','deployer_ids':['alice'],'backup_instructions':'更新前备份',**extra}

def create(c):
    r=c.post('/api/v1/deployments',json=payload());assert r.status_code==200,r.text;return r.json()

def test_deployment_credentials_private_encrypted_and_explicit_reveal(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');row=create(c)
    assert row['has_server_password'] and 'server_password' not in row and 'server-secret-value' not in str(row)
    from task_center.deployment_models import Deployment
    with factory() as db:
        stored=db.get(Deployment,row['id']);assert stored.server_secret and stored.server_secret!='server-secret-value'
    login('bob')
    path='/api/v1/deployments/'+row['id']
    summary=c.get(path).json()
    assert c.get('/api/v1/deployments').json()==[summary]
    assert summary['id']==row['id'] and not summary['can_edit'] and not summary['can_manage_deployers']
    assert summary['server_ip']=='192.0.2.10' and summary['deploy_directory']=='/opt/app'
    assert not set(summary) & {'server_password','database_password','server_username','database_username',
                               'database_address','backup_instructions','source_reference','source_secret'}
    for kind in ('server','database','source'):
        assert c.post(path+'/reveal',json={'kind':kind}).status_code==403
    assert c.patch(path,json={'expected_version':row['version'],'notes':'不得修改'}).status_code==403
    assert c.post('/api/v1/deployments',json=payload(name='不得创建')).status_code==403
    login('alice');assert c.get('/api/v1/deployments/'+row['id']).status_code==200
    r=c.post('/api/v1/deployments/'+row['id']+'/reveal',json={'kind':'database'});assert r.json()['password']=='database-secret-value'
    r=c.patch('/api/v1/deployments/'+row['id'],json={'expected_version':row['version'],'status':'deployed'});assert r.status_code==200
    assert r.json()['last_deployed_at']

def test_deployment_optimistic_changes_and_deployer_cannot_expand_access(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');row=create(c);path='/api/v1/deployments/'+row['id']
    login('alice');r=c.patch(path,json={'expected_version':row['version'],'deployer_ids':['bob']});assert r.status_code==403
    r=c.patch(path,json={'expected_version':row['version'],'restart_instructions':'restart service','server_password':''});assert r.status_code==200
    assert c.patch(path,json={'expected_version':row['version'],'notes':'stale'}).status_code==409
    assert c.post(path+'/reveal',json={'kind':'server'}).json()['password']=='server-secret-value'
    assert c.patch(path,json={'expected_version':r.json()['version'],'server_password':None}).json()['has_server_password'] is False

def test_global_admin_needs_project_membership_to_read_deployment(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');row=create(c)
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).where(ProjectMember.user_id=='admin',ProjectMember.project_id=='project')));db.commit()
    assert c.get('/api/v1/deployments').json()==[]
    assert c.get('/api/v1/deployments/'+row['id']).status_code==404

@pytest.mark.parametrize('changes',[{'server_ip':'bad;command'},{'database_address':'postgresql://name:password@host/db'},{'status':'bad'},{'environment':'bad'},{'deployer_ids':['missing']},{'project_id':'secret'},{'customer_id':'not-related'}])
def test_deployment_invalid_input_rejected_without_persistence(api_ctx,monkeypatch,changes):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,_,_=api_ctx;login('admin');r=c.post('/api/v1/deployments',json=payload(**changes));assert r.status_code in (400,403,404)
    assert c.get('/api/v1/deployments').json()==[]

def test_missing_encryption_key_cannot_store_plaintext_password(api_ctx,monkeypatch):
    monkeypatch.delenv('TASK_CENTER_MAIL_MASTER_KEY',raising=False);monkeypatch.delenv('TASK_CENTER_MAIL_MASTER_KEY_FILE',raising=False)
    monkeypatch.delenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',raising=False);monkeypatch.delenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY_FILE',raising=False)
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');r=c.post('/api/v1/deployments',json=payload());assert r.status_code==503
    assert 'server-secret-value' not in r.text and c.get('/api/v1/deployments').json()==[]

def test_source_reveal_does_not_expose_whole_file_to_one_project_staff(api_ctx,monkeypatch):
    import json,base64,hashlib
    from task_center.deployment_models import Deployment
    from task_center.deployments import encrypt
    from task_center.models import ProjectMember
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');row=create(c)
    raw=b'original with other project private secret';sha=hashlib.sha256(raw).hexdigest()
    with factory() as db:
        first=db.get(Deployment,row['id']);first.source_reference={'file':'source.xlsx','file_sha256':sha};first.source_secret=encrypt(json.dumps({'row_values':['this project only'],'original_document':{'filename':'source.xlsx','sha256':sha,'encoding':'base64','content':base64.b64encode(raw).decode()}}))
        db.add(Deployment(project_id='secret',customer_key='',name='其他项目',environment='production',status='deployed',deployer_ids=[],source_reference={'file':'source.xlsx','file_sha256':sha},created_by='admin',updated_by='admin'));db.commit()
    login('alice');r=c.post('/api/v1/deployments/'+row['id']+'/reveal',json={'kind':'source'});assert r.status_code==200
    assert 'original_document' not in json.loads(r.json()['source']) and base64.b64encode(raw).decode() not in r.text
    assert c.get('/api/v1/deployments/'+row['id']+'/source-document').status_code==404
    login('admin');assert c.get('/api/v1/deployments/'+row['id']+'/source-document').status_code==404
    with factory() as db:db.add(ProjectMember(project_id='secret',user_id='admin',role='manager'));db.commit()
    # 未结构化sheet可能不对应档案；即使全部已知项目有权，也不提供整文件下载。
    assert c.get('/api/v1/deployments/'+row['id']+'/source-document').status_code==404

@pytest.fixture(autouse=True)
def reset_payload():
    payload.implementation=False

def test_deployer_can_read_summary_but_cannot_edit_or_reveal(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');r=c.post('/api/v1/deployments',json=payload(implementation_owner_ids=[]));assert r.status_code==200;row=r.json()
    login('alice')
    path='/api/v1/deployments/'+row['id']
    assert c.get(path).json()['can_edit'] is False
    assert c.patch(path,json={'expected_version':row['version'],'status':'deployed'}).status_code==403
    assert c.post(path+'/reveal',json={'kind':'server'}).status_code==403

def test_implementation_requires_valid_project_customer_binding(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,_,_=api_ctx;login('admin')
    assert c.post('/api/v1/deployments',json=payload()).status_code==400


def test_project_customer_implementation_routes_share_same_record_and_permission(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    from task_center.models import ProjectCustomer
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin')
    with factory() as db:link=db.scalar(select(ProjectCustomer).where(ProjectCustomer.customer_id=='impl-customer'));link_id=link.id
    data=payload();data.pop('project_id');data.pop('customer_id')
    result=c.post(f'/api/v1/project-customers/{link_id}/implementations',json=data)
    assert result.status_code==200,result.text
    row=result.json();assert row['project_customer_id']==link_id and row['customer_id']=='impl-customer'
    assert [r['id'] for r in c.get(f'/api/v1/project-customers/{link_id}/implementations').json()]==[row['id']]
    login('bob')
    assert c.get(f'/api/v1/project-customers/{link_id}/implementations').json()==[
        c.get('/api/v1/deployments/'+row['id']).json()]


def test_member_deployments_intersect_customer_project_and_live_membership(api_ctx,monkeypatch):
    from task_center.models import Customer,ProjectCustomer
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    c,login,factory,_=api_ctx
    grant_implementation(factory)
    with factory() as db:
        db.add(Customer(id='second',name='另一客户'))
        db.flush()
        db.add_all([ProjectCustomer(project_id='project',customer_id='second'),
                    ProjectCustomer(project_id='secret',customer_id='impl-customer'),
                    ProjectMember(project_id='secret',user_id='admin',role='manager')])
        db.commit()
    login('admin')
    first=create(c)
    other=c.post('/api/v1/deployments',json=payload(customer_id='second',name='另一客户环境')).json()
    hidden=c.post('/api/v1/deployments',json=payload(project_id='secret',name='同一客户的其他项目',
                                                   implementation_owner_ids=[],deployer_ids=[])).json()
    login('bob')
    def ids(**filters):
        return {r['id'] for r in c.get('/api/v1/deployments',params=filters).json()}
    assert ids()=={first['id'],other['id']}
    assert ids(customer_id='impl-customer')=={first['id']}
    assert ids(project_id='project',customer_id='second')=={other['id']}
    assert not ids(project_customer_id=first['project_customer_id'],customer_id='second')
    assert not ids(project_id='secret')
    assert c.get(f"/api/v1/project-customers/{hidden['project_customer_id']}/implementations").json()==[]
    assert c.get('/api/v1/deployments/'+hidden['id']).status_code==404
    with factory() as db:
        db.delete(db.scalar(select(ProjectMember).filter_by(project_id='project',user_id='bob')))
        db.commit()
    assert not ids()
    path='/api/v1/deployments/'+first['id']
    assert c.get(path).status_code==404
    assert c.post(path+'/reveal',json={'kind':'server'}).status_code==404

def test_implementation_owner_cannot_rebind_and_stale_binding_revokes_access(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    from task_center.models import ProjectCustomer
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin');row=create(c)
    login('alice');path='/api/v1/deployments/'+row['id']
    assert c.patch(path,json={'expected_version':row['version'],'project_customer_id':row['project_customer_id']}).status_code==403
    with factory() as db:
        db.get(ProjectCustomer,row['project_customer_id']).project_id='secret';db.commit()
    assert c.get(path).status_code==404


def test_implementation_explicit_link_rejects_conflicting_project_or_customer(api_ctx,monkeypatch):
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    from task_center.models import ProjectCustomer
    c,login,factory,_=api_ctx;grant_implementation(factory);login('admin')
    with factory() as db:link_id=db.scalar(select(ProjectCustomer.id).where(ProjectCustomer.customer_id=='impl-customer'))
    for changes in ({'project_id':'secret'},{'customer_id':None},{'project_customer_id':'missing'}):
        assert c.post('/api/v1/deployments',json=payload(project_customer_id=link_id,**changes) if 'project_customer_id' not in changes else payload(**changes)).status_code==400
