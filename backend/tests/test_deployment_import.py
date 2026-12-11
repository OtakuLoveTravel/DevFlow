"""合成凭据验证部署源解析、加密与重复导入。"""
import json
from pathlib import Path
import pytest
from openpyxl import Workbook
from cryptography.fernet import Fernet
from sqlalchemy import select
from task_center.core.security import Principal
from test_api import api_ctx


def source(tmp_path):
    p=tmp_path/'合成客户部署.xlsx'
    w=Workbook();s=w.active;s.title='部署'
    s.append(['系统名称','数据库IP','数据库用户名','数据库密码','数据库服务名','服务器IP','服务器账号','服务器密码','部署位置','部署人员'])
    s.append(['合成项目','192.0.2.2','db-user','synthetic-db-password','schema1','192.0.2.1','deploy-user','synthetic-server-password','/opt/one','Alice'])
    s.append([None,None,None,None,None,None,None,None,'/opt/two',None]);s.merge_cells('A2:A3')
    w.save(p);return p


def test_parser_splits_services_by_deploy_path_without_guessing_people(tmp_path):
    from task_center.deployment_import import parse_document
    doc=parse_document(source(tmp_path))
    assert len(doc['records'])==2
    assert [r['service'] for r in doc['records']]==['合成项目','合成项目']
    assert doc['records'][0]['fields']['server_password']=='synthetic-server-password'
    assert doc['records'][1]['fields']['deploy_directory']=='/opt/two'
    assert doc['records'][0]['deployer_names']==['Alice']
    assert 'synthetic-server-password' not in json.dumps(doc['records'][0]['reference'])


def test_import_encrypted_source_idempotency_and_preserves_manual_fields(api_ctx,tmp_path,monkeypatch):
    from task_center.deployment_import import import_documents
    from task_center.deployment_models import Deployment
    from task_center.deployments import decrypt
    from task_center.models import ProjectMember
    monkeypatch.setenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx;p=source(tmp_path);actor=Principal('admin','admin','Admin')
    with factory() as db:
        report=import_documents(db,actor,[p]);assert report['created']==2
        rows=list(db.scalars(select(Deployment)));assert len(rows)==2
        row=next(r for r in rows if r.deploy_directory=='/opt/one')
        assert row.server_secret!='synthetic-server-password'
        assert 'synthetic-server-password' in decrypt(row.source_secret)
        assert decrypt(row.database_secret)=='synthetic-db-password'
        assert 'synthetic-server-password' not in row.notes
        assert db.scalar(select(ProjectMember).where(ProjectMember.project_id==row.project_id,ProjectMember.user_id=='admin')).role=='manager'
        row.notes='人工修改';db.commit()
        again=import_documents(db,actor,[p]);assert again['created']==0 and again['skipped']==2
        assert db.get(Deployment,row.id).notes=='人工修改'


def test_import_rejects_non_admin_before_authorization_changes(api_ctx,tmp_path):
    from task_center.deployment_import import import_documents
    from task_center.core.errors import AppError
    _,_,factory,_=api_ctx
    with factory() as db:
        with pytest.raises(AppError):import_documents(db,Principal('alice','member','Alice'),[source(tmp_path)])


def test_existing_project_requires_explicit_manager_and_rolls_back(api_ctx,tmp_path,monkeypatch):
    from task_center.deployment_import import import_documents
    from task_center.core.errors import AppError
    from task_center.models import Project,ProjectMember
    from task_center.deployment_models import Deployment
    monkeypatch.setenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx
    with factory() as db:
        db.add(Project(id='existing-import',name='合成项目'));db.commit()
        with pytest.raises(AppError):import_documents(db,Principal('admin','admin','Admin'),[source(tmp_path)])
        assert not db.scalar(select(ProjectMember.id).where(ProjectMember.project_id=='existing-import'))
        assert not db.scalar(select(Deployment.id))


def test_inventory_uses_application_column_and_resets_server_credentials(tmp_path):
    from task_center.deployment_import import parse_document
    p=tmp_path/'服务器清单.xlsx';w=Workbook();s=w.active
    s.append(['服务器名称','IP地址','管理账号','管理密码','系统','应用名称'])
    s.append(['不是项目甲','192.0.2.1','root','first-password','Linux','真实应用'])
    s.append(['不是项目乙','192.0.2.2','operator','second-password','Linux',None])
    w.save(p);d=parse_document(p)
    assert [r['service'] for r in d['records']]==['真实应用','服务器资源']
    assert d['records'][1]['fields']['server_password']=='second-password'


def test_text_explicit_server_database_and_restart_fields(tmp_path):
    from task_center.deployment_import import parse_document
    p=tmp_path/'合成.txt'
    p.write_text('合成应用\n服务器IP：192.0.2.10\n服务器账号密码：root:synthetic-server\n数据库pg 192.0.2.20 dbuser synthetic-db\n配置文件目录：/opt/service\n重启tomcat：systemctl restart synthetic\n')
    r=parse_document(p)['records'][0]
    assert r['fields']['server_ip']=='192.0.2.10'
    assert r['fields']['server_username']=='root'
    assert r['fields']['server_password']=='synthetic-server'
    assert r['fields']['database_address']=='192.0.2.20'
    assert r['fields']['database_password']=='synthetic-db'
    assert r['fields']['restart_instructions']=='systemctl restart synthetic'


def test_source_deployment_status_does_not_invent_deployment_date(api_ctx,tmp_path,monkeypatch):
    from task_center.deployment_import import import_documents
    from task_center.deployment_models import Deployment
    monkeypatch.setenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx
    with factory() as db:
        import_documents(db,Principal('admin','admin','Admin'),[source(tmp_path)])
        for row in db.scalars(select(Deployment)):
            assert row.status=='deployed'
            assert row.last_deployed_at is None
            assert row.source_reference['status_basis']=='原部署清单记录，未进行在线探测'


def test_import_redacts_credentials_from_plain_fields_across_records(api_ctx,tmp_path,monkeypatch):
    from task_center.deployment_import import import_documents
    from task_center.deployment_models import Deployment
    from task_center.deployments import decrypt
    monkeypatch.setenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx
    p=source(tmp_path);w=__import__('openpyxl').load_workbook(p);s=w.active
    s.cell(2,7,'synthetic-server-password')
    s.cell(2,9,'/opt/synthetic-db-password')
    s.cell(3,2,'synthetic-server-password:5432')
    w.save(p)
    with factory() as db:
        report=import_documents(db,Principal('admin','admin','Admin'),[p])
        assert report['redacted_fields']>=3
        rows=list(db.scalars(select(Deployment)))
        assert len(rows)==2
        for row in rows:
            plain={c.name:getattr(row,c.name) for c in Deployment.__table__.columns if c.name not in ('server_secret','database_secret','source_secret')}
            value=json.dumps(plain,ensure_ascii=False)
            assert 'synthetic-server-password' not in value
            assert 'synthetic-db-password' not in value
            assert row.source_reference['redacted_fields']
            assert 'synthetic-server-password' in decrypt(row.source_secret)
        second=next(r for r in rows if r.source_reference['row']==3)
        assert second.database_address=='[凭据已隐藏]:5432'
        assert second.source_reference['redacted_fields']==['database_address','server_username']


def test_short_password_exact_username_is_redacted_but_directory_substring_is_kept(api_ctx,tmp_path,monkeypatch):
    from task_center.deployment_import import import_documents
    from task_center.deployment_models import Deployment
    from task_center.deployments import decrypt
    monkeypatch.setenv('TASK_CENTER_DEPLOYMENT_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx;p=source(tmp_path)
    w=__import__('openpyxl').load_workbook(p);s=w.active
    s.cell(2,3,'ab');s.cell(2,4,'ab');s.cell(2,9,'/opt/ab');w.save(p)
    with factory() as db:
        import_documents(db,Principal('admin','admin','Admin'),[p])
        rows=list(db.scalars(select(Deployment)))
        assert all(row.database_username=='[凭据已隐藏]' for row in rows)
        row=next(r for r in rows if r.source_reference['row']==2)
        assert row.deploy_directory=='/opt/ab'
        assert decrypt(row.database_secret)=='ab'
        assert json.loads(decrypt(row.source_secret))['parsed_fields']['database_username']=='ab'


def test_sanitizer_ignores_placeholder_secrets_and_replaces_long_substrings():
    from task_center.deployment_import import sanitize_public_fields
    fields={'a':'-','b':'无','c':'N/A','d':'/opt/ab','e':'/opt/long-pass','f':'ab','environment':'production'}
    sanitized,redacted=sanitize_public_fields(fields,['','-','无','N/A','ab','long-pass'])
    assert sanitized=={**fields,'e':'/opt/[凭据已隐藏]','f':'[凭据已隐藏]'}
    assert redacted==['e','f']
    assert fields['e']=='/opt/long-pass'
