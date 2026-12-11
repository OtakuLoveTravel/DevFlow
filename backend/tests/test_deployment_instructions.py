"""从明确备注补齐目录/启动说明，保持原记录身份、人工维护与来源。"""
from copy import deepcopy
import json
from pathlib import Path
import pytest
from cryptography.fernet import Fernet
from openpyxl import Workbook
from sqlalchemy import select,func
from test_api import api_ctx
from task_center.core.security import principal_for_user
from task_center.models import User,AuditEvent
from task_center.deployment_models import Deployment
from task_center.deployment_import import parse_document,import_documents
from task_center.deployments import DeploymentService,decrypt,encrypt


def workbook(tmp_path,rows,headers=None):
    path=tmp_path/'合成已部署.xlsx';w=Workbook();s=w.active;s.title='部署';s.append(headers or ['系统名称','服务器IP','服务器账号','服务器密码','备注'])
    for row in rows:s.append(row)
    w.save(path);return path


def test_trailing_explicit_notes_extract_linux_windows_paths_and_startup(tmp_path):
    path=workbook(tmp_path,[['系统一','192.0.2.1','root','test-password','部署目录：/opt/app\n启动命令：bash /opt/app/start.sh'],['系统二','192.0.2.2','root','test-password',r'部署路径：D:\apps\service'+'\n启动：docker compose up -d'],['系统三','192.0.2.3','root','test-password','# 仅注释，不是已执行命令\nsystemctl start sample.service']])
    records=parse_document(path)['records']
    assert len(records)==3
    assert records[0]['fields']['deploy_directory']=='/opt/app'
    assert records[0]['fields']['startup_instructions']=='bash /opt/app/start.sh'
    assert records[1]['fields']['deploy_directory']==r'D:\apps\service'
    assert records[1]['fields']['startup_instructions']=='docker compose up -d'
    assert records[2]['fields']['startup_instructions']=='systemctl start sample.service'
    assert '# 仅注释' in records[2]['fields']['notes']


@pytest.mark.parametrize('note',['https://example.test/download/app','密码：/looks/like/path','启动文件：startup.sh','/opt/app/start.sh','https://user:secret@example.test/opt/app','# systemctl start should-not-be-inferred'])
def test_non_directory_notes_not_invented_as_deploy_path(tmp_path,note):
    record=parse_document(workbook(tmp_path,[['系统','192.0.2.1','root','synth',note]]))['records'][0]
    assert not record['fields'].get('deploy_directory')
    if note.startswith('#'):assert not record['fields'].get('startup_instructions')


def test_special_rows_link_only_same_explicit_service_and_keep_identity(tmp_path):
    path=workbook(tmp_path,[['系统一','192.0.2.1','root','synth',''],['系统一配置地址','/opt/service','','',''],['系统一启动命令','bash /opt/service/start.sh','','',''],['系统二','192.0.2.2','root','synth',''],['unknown启动命令','systemctl start unknown','','','']])
    doc=parse_document(path);records=doc['records']
    assert [(r['service'],r['reference']['row']) for r in records]==[('系统一',2),('系统二',5)]
    assert records[0]['fields']['deploy_directory']=='/opt/service'
    assert records[0]['fields']['startup_instructions']=='bash /opt/service/start.sh'
    assert not records[1]['fields'].get('startup_instructions')
    assert [r['row'] for r in records[0]['source']['instruction_supplement_rows']]==[3,4]
    assert any(w['code']=='INSTRUCTION_SERVICE_UNMATCHED' and w['row']==6 for w in doc['warnings'])


def test_last_password_column_never_interpreted_as_directory(tmp_path):
    doc=parse_document(workbook(tmp_path,[['系统','192.0.2.1','root','/looks/like/path']],['系统名称','服务器IP','服务器账号','服务器密码']))
    assert not doc['records'][0]['fields'].get('deploy_directory')


def test_backfill_instructions_only_updates_matching_old_values_and_is_idempotent(api_ctx,monkeypatch,tmp_path):
    from task_center.deployment_import import backfill_deployment_instructions
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx;path=workbook(tmp_path,[['系统一','192.0.2.1','root','synth-secret','部署目录：/opt/app\n启动命令：bash /opt/app/start.sh']])
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));report=import_documents(db,actor,[path]);assert report['created']==1
        row=db.scalar(select(Deployment));original_ref=deepcopy(row.source_reference);source=json.loads(decrypt(row.source_secret))
        # 模拟旧版导入已归档原文但遗漏备注映射。
        for field in ('deploy_directory','startup_instructions','notes'):setattr(row,field,'');source['parsed_fields'].pop(field,None)
        row.source_secret=encrypt(json.dumps(source));db.commit();original_secret=row.server_secret
        doc=parse_document(path);before_version=row.version
        result=backfill_deployment_instructions(db,actor,[doc]);db.commit()
        assert result['updated']==1 and result['matched']==1 and row.version==before_version+1
        assert DeploymentService(db,actor).detail(row.id)['startup_instructions']=='bash /opt/app/start.sh'
        assert row.deploy_directory=='/opt/app' and row.server_secret==original_secret
        assert all(row.source_reference[k]==v for k,v in original_ref.items())
        snapshot=row.source_secret
        assert backfill_deployment_instructions(db,actor,[doc])['updated']==0
        db.commit();assert row.source_secret==snapshot and row.version==before_version+1
        assert db.scalar(select(func.count()).select_from(Deployment))==1
        assert db.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.action=='deployment.instructions.backfill'))==1


def test_backfill_preserves_manual_override_and_ignores_wrong_source(api_ctx,monkeypatch,tmp_path):
    from task_center.deployment_import import backfill_deployment_instructions
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx;path=workbook(tmp_path,[['系统一','192.0.2.1','root','synth-secret','部署目录：/opt/original\n启动命令：bash /opt/original/start.sh']])
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));import_documents(db,actor,[path]);row=db.scalar(select(Deployment))
        DeploymentService(db,actor).patch(row.id,{'expected_version':row.version,'deploy_directory':'/opt/manual','startup_instructions':''})
        original=deepcopy(DeploymentService(db,actor).detail(row.id));version=row.version
        result=backfill_deployment_instructions(db,actor,[parse_document(path)]);db.commit()
        assert result['updated']==0 and result['skipped_manual']>=2
        assert row.version==version and row.deploy_directory=='/opt/manual' and not row.startup_instructions
        wrong=deepcopy(parse_document(path));wrong['records'][0]['reference']['file_sha256']='wrong'
        assert backfill_deployment_instructions(db,actor,[wrong])['unmatched']==1
        assert row.deploy_directory==original['deploy_directory']


def test_human_startup_notes_and_merged_cells_are_preserved(tmp_path):
    path=workbook(tmp_path,[['系统一','192.0.2.1','root','synth','进入安装目录运行启动脚本'],['系统一','192.0.2.2','root','synth',''],['系统二','192.0.2.3','root','synth','部署位置：/opt/second，进入该目录启动程序']])
    from openpyxl import load_workbook
    w=load_workbook(path);w.active.merge_cells('E2:E3');w.save(path);w.close()
    records=parse_document(path)['records']
    assert records[0]['fields']['startup_instructions']=='进入安装目录运行启动脚本'
    assert records[1]['fields']['startup_instructions']=='进入安装目录运行启动脚本'
    assert records[2]['fields']['startup_instructions']=='部署位置：/opt/second，进入该目录启动程序'
    assert records[2]['fields']['deploy_directory']=='/opt/second'


def test_absolute_executable_with_flags_is_not_mistaken_for_directory_or_startup(tmp_path):
    doc=parse_document(workbook(tmp_path,[['系统','192.0.2.1','root','synth','/usr/bin/inspect -x']]))
    fields=doc['records'][0]['fields']
    assert fields['notes']=='/usr/bin/inspect -x'
    assert not fields.get('deploy_directory') and not fields.get('startup_instructions')


def test_negative_startup_status_is_notes_not_an_invented_instruction(tmp_path):
    fields=parse_document(workbook(tmp_path,[['系统','192.0.2.1','root','synth','未启动']]))['records'][0]['fields']
    assert fields['notes']=='未启动' and not fields.get('startup_instructions')


def test_ambiguous_same_service_installs_do_not_receive_special_commands(tmp_path):
    doc=parse_document(workbook(tmp_path,[['系统','192.0.2.1','root','synth',''],['系统','192.0.2.2','root','synth',''],['系统启动命令','systemctl start synth','','','']]))
    assert len(doc['records'])==2 and not any(r['fields'].get('startup_instructions') for r in doc['records'])
    assert doc['warnings'][0]['code']=='INSTRUCTION_SERVICE_AMBIGUOUS'


def test_backfill_empty_duplicate_and_project_permission_boundaries(api_ctx,monkeypatch,tmp_path):
    from task_center.deployment_import import backfill_deployment_instructions
    from task_center.core.errors import AppError
    from task_center.models import ProjectMember
    monkeypatch.setenv('TASK_CENTER_MAIL_MASTER_KEY',Fernet.generate_key().decode())
    _,_,factory,_=api_ctx;path=workbook(tmp_path,[['系统','192.0.2.1','root','synth','启动：systemctl start synth']]);doc=parse_document(path)
    with factory() as db:
        actor=principal_for_user(db.get(User,'admin'));import_documents(db,actor,[path]);row=db.scalar(select(Deployment));before=row.version
        assert backfill_deployment_instructions(db,actor,[])['updated']==0
        with pytest.raises(AppError) as error:backfill_deployment_instructions(db,actor,[doc,doc])
        assert error.value.code=='IMPORT_SOURCE_INVALID' and row.version==before
        db.scalar(select(ProjectMember).where(ProjectMember.project_id==row.project_id,ProjectMember.user_id=='admin')).role='member';db.commit()
        with pytest.raises(AppError) as error:backfill_deployment_instructions(db,actor,[doc])
        assert error.value.code=='FORBIDDEN' and row.version==before
