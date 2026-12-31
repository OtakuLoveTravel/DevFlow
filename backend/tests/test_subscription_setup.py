import importlib.util
import json
from pathlib import Path

import pytest


def module():
    p=Path(__file__).resolve().parents[2]/'skills/devflow-subscription/scripts/subscribe.py'
    spec=importlib.util.spec_from_file_location('subscribe_client',p)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def resources(tmp_path):
    key=tmp_path/'personal-key';key.write_text('private-test-value');key.chmod(0o600)
    manifest={'schema_version':1,'base_url':'http://127.0.0.1:8000','mcp_url':'http://127.0.0.1:8000/mcp',
              'profile_url':'http://127.0.0.1:8000/api/v1/agent-subscription/profile',
              'skill_url':'http://127.0.0.1:8000/agent-subscription/SKILL.md','bundle_url':'http://127.0.0.1:8000/agent-subscription/bundle.zip',
              'bundle_sha256':'a'*64,'skill_sha256':'b'*64,'schedule':{'status':'PAUSED','scan_interval_seconds':300,'progress_interval_seconds':1800}}
    profile={'account_name':'成员甲','user_id':'alice','credential_id':'key1','project_ids':['p1']}
    return key,manifest,profile


def test_private_http_requires_explicit_client_origin_and_exact_port(tmp_path, monkeypatch):
    m=module()
    _,manifest,_=resources(tmp_path)
    local=manifest['base_url']
    url='http://10.20.30.40:8000'
    for field in ('base_url','mcp_url','profile_url','skill_url','bundle_url'):
        manifest[field]=manifest[field].replace(local,url)
    monkeypatch.delenv('DEVFLOW_TRUSTED_HTTP_ORIGIN',raising=False)
    subscription=url+'/agent-subscription'
    with pytest.raises(m.SetupError,match='HTTPS_REQUIRED'):
        m.validate_manifest(subscription,manifest)
    for invalid in ('http://10.20.30.40:8001','http://10.20.30.41:8000',url+'/path','*'):
        monkeypatch.setenv('DEVFLOW_TRUSTED_HTTP_ORIGIN',invalid)
        with pytest.raises(m.SetupError,match='HTTPS_REQUIRED'):
            m.validate_manifest(subscription,manifest)
    monkeypatch.setenv('DEVFLOW_TRUSTED_HTTP_ORIGIN',url)
    m.validate_manifest(subscription,manifest)
    manifest['profile_url']='http://10.20.30.41:8000/profile'
    with pytest.raises(m.SetupError,match='ORIGIN_MISMATCH'):
        m.validate_manifest(subscription,manifest)


def test_trusted_origin_never_allows_public_plaintext(tmp_path,monkeypatch):
    m=module()
    _,manifest,_=resources(tmp_path)
    url='http://tasks.example.org'
    monkeypatch.setenv('DEVFLOW_TRUSTED_HTTP_ORIGIN',url)
    with pytest.raises(m.SetupError,match='HTTPS_REQUIRED'):
        m.validate_manifest(url+'/agent-subscription',manifest)


def test_personal_config_uses_verified_owner_and_starts_active(tmp_path):
    m=module();key,manifest,profile=resources(tmp_path)
    config=m.personal_config(manifest,profile,'成员甲',key,tmp_path/'installed',{'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}})
    assert config['user_id']=='alice' and config['credential_id']=='key1'
    assert config['account_name']=='成员甲' and config['paused'] is False
    assert config['mcp_url']=='http://127.0.0.1:8000/mcp'
    assert config['insecure_http_hosts']==['127.0.0.1']
    assert 'private-test-value' not in json.dumps(config)


@pytest.mark.parametrize('change',['account','foreign_project','relative_directory'])
def test_setup_rejects_identity_and_mapping_conflicts(tmp_path,change):
    m=module();key,manifest,profile=resources(tmp_path)
    name='成员乙' if change=='account' else '成员甲'
    project='p2' if change=='foreign_project' else 'p1'
    directory='relative' if change=='relative_directory' else str(tmp_path)
    with pytest.raises(m.SetupError):m.personal_config(manifest,profile,name,key,tmp_path/'installed',{project:{'directory':directory,'codex_project_id':'desktop1'}})


@pytest.mark.parametrize('field',['mcp_url','profile_url','skill_url','bundle_url'])
def test_manifest_rejects_cross_origin_credentials_or_downloads(tmp_path,field):
    m=module();_,manifest,_=resources(tmp_path);manifest[field]='https://evil.example/steal'
    with pytest.raises(m.SetupError,match='ORIGIN_MISMATCH'):m.validate_manifest('http://127.0.0.1:8000/agent-subscription',manifest)


def test_safe_extract_rejects_zip_traversal(tmp_path):
    import io,zipfile
    m=module();stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:z.writestr('../escape','bad')
    with pytest.raises(m.SetupError,match='UNSAFE_ARCHIVE'):m.extract_bundle(stream.getvalue(),tmp_path/'install')
    assert not (tmp_path/'escape').exists()


def test_different_users_have_separate_state_roots(tmp_path):
    m=module();key,manifest,p=resources(tmp_path);mapping={'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}}
    first=m.personal_config(manifest,p,'成员甲',key,tmp_path/'installed',mapping)
    second=m.personal_config(manifest,{**p,'account_name':'成员乙','user_id':'bob','credential_id':'key2'},'成员乙',key,tmp_path/'installed',mapping)
    assert first['state_dir']!=second['state_dir']


def test_schedule_descriptor_is_active_and_outside_business_project(tmp_path):
    m=module();key,manifest,p=resources(tmp_path)
    c=m.personal_config(manifest,p,'成员甲',key,tmp_path/'installed',{'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}})
    result=m.schedule_descriptor(c,tmp_path/'config.json',tmp_path/'installed')
    assert result['status']=='ACTIVE' and result['projectId'] is None
    assert c['controller_directory'] == str(tmp_path/'installed/personal'/Path(c['state_dir']).parent.name)
    assert result['rrule']=='FREQ=MINUTELY;INTERVAL=30'
    assert 'wait-completion' in result['prompt'] and 'scan --completion' in result['prompt']
    assert result['kind']=='heartbeat' and result['destination']=='local'
    assert result['targetThreadId'] is None
    assert str(tmp_path/'config.json') in result['prompt']
    assert 'private-test-value' not in result['prompt']


def test_install_is_personal_idempotent_and_preserves_pause_choice(tmp_path,mcp_db,monkeypatch):
    from fastapi.testclient import TestClient
    from task_center.main import app
    from urllib.parse import urlsplit
    m=module();c=TestClient(app);monkeypatch.setenv('TASK_CENTER_PUBLIC_URL','http://127.0.0.1:8000')
    key=tmp_path/'key';key.write_text(mcp_db['token']);key.chmod(0o600)
    def fetch(url,headers=None,limit=4194304):
        response=c.get(urlsplit(url).path,headers=headers or {})
        if response.status_code!=200:raise m.SetupError('HTTP_'+str(response.status_code))
        return response.content
    monkeypatch.setattr(m,'fetch',fetch)
    mapping={'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}}
    first=m.install('http://127.0.0.1:8000/agent-subscription','成员甲',key,tmp_path/'skills',mapping)
    config=Path(first['config']);data=json.loads(config.read_text());assert data['paused'] is False
    data['paused']=True;config.write_text(json.dumps(data))
    again=m.install('http://127.0.0.1:8000/agent-subscription','成员甲',key,tmp_path/'skills',mapping)
    assert again['unchanged'] and json.loads(config.read_text())['paused'] is True
    assert key.read_text()==mcp_db['token']
    assert Path(first['installed'],'runtime/scripts/codex_runner.py').is_file()
    assert config.stat().st_mode & 0o077==0
    assert mcp_db['token'] not in Path(first['schedule']).read_text()
    def no_download(url,*args,**kwargs):
        assert not url.endswith('bundle.zip')
        return fetch(url,*args,**kwargs)
    monkeypatch.setattr(m,'fetch',no_download)
    repeated=m.install('http://127.0.0.1:8000/agent-subscription','成员甲',key,tmp_path/'skills',mapping,update=True)
    prompt=json.loads(Path(first['schedule']).read_bytes())['prompt']
    assert repeated['unchanged'] and 'send_message_to_thread' in prompt
    assert '--resume-authorized' in prompt and '不能代替本人授权' in prompt


def test_personal_supervisor_labels_are_distinct(tmp_path):
    import importlib.util
    spec=importlib.util.spec_from_file_location('personal_supervisor',Path(__file__).resolve().parents[2]/'scripts/codex_supervisor.py')
    s=importlib.util.module_from_spec(spec);spec.loader.exec_module(s)
    one=s.service_plist('/python','/script',tmp_path/'one/config.json',{'controller_directory':str(tmp_path),'credential_id':'one'})
    two=s.service_plist('/python','/script',tmp_path/'two/config.json',{'controller_directory':str(tmp_path),'credential_id':'two'})
    assert one['Label']!=two['Label']


from test_mcp import mcp_db


def test_new_personal_config_defaults_to_six_slots(tmp_path):
    m=module();key,manifest,profile=resources(tmp_path)
    result=m.personal_config(manifest,profile,'成员甲',key,tmp_path/'installed',{'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}})
    assert result['max_parallel_tasks']==6
    assert result['paused'] is False


@pytest.fixture
def update_subscription(tmp_path,monkeypatch):
    import io,zipfile,hashlib
    m=module();key,manifest,profile=resources(tmp_path);version=['one']
    def package():
        stream=io.BytesIO()
        # 清单和下载会分别生成同一版包。与正式打包保持一致，不把当前时间写入 ZIP。
        stamp=(2026,1,1,0,0,0)
        with zipfile.ZipFile(stream,'w') as z:
            z.writestr(zipfile.ZipInfo('devflow-subscription/SKILL.md',stamp),version[0])
            z.writestr(zipfile.ZipInfo('devflow-subscription/runtime/scripts/codex_runner.py',stamp),'# runtime '+version[0])
        return stream.getvalue()
    def fetch(url,headers=None,limit=4194304):
        if url.endswith('/profile'):return json.dumps(profile).encode()
        if url.endswith('/bundle.zip'):return package()
        actual={**manifest,'bundle_sha256':hashlib.sha256(package()).hexdigest(),'skill_sha256':hashlib.sha256(version[0].encode()).hexdigest()}
        return json.dumps(actual).encode()
    monkeypatch.setattr(m,'fetch',fetch)
    mapping={'p1':{'directory':str(tmp_path),'codex_project_id':'desktop1'}}
    result=m.install(manifest['base_url']+'/agent-subscription','成员甲',key,tmp_path/'skills',mapping)
    version[0]='two'
    return m,key,manifest,profile,mapping,result


@pytest.mark.parametrize('paused',[True,False])
def test_resubscribe_updates_skill_schedule_and_preserves_personal_state(update_subscription,paused):
    m,key,manifest,profile,mapping,first=update_subscription
    config=Path(first['config']);old=json.loads(config.read_text());old.update(paused=paused,max_parallel_tasks=3,
        controller_directory=mapping['p1']['directory'],controller_project_id='desktop1')
    config.write_text(json.dumps(old))
    state=Path(old['state_dir']);state.mkdir(parents=True)
    (state/'state.json').write_text(json.dumps({'schema':1,'jobs':{},'history':[{'run_id':'old'}]}))
    schedule=Path(first['schedule']);s=json.loads(schedule.read_text());s.update(automation_id='existing-cron',targetThreadId='single-controller');schedule.write_text(json.dumps(s))
    again=m.install(manifest['base_url']+'/agent-subscription','成员甲',key,Path(first['installed']).parent,mapping,update=True,max_parallel_tasks=6)
    assert again['updated']
    assert Path(first['installed'],'SKILL.md').read_text()=='two'
    c=json.loads(config.read_text());assert c['paused']==paused and c['max_parallel_tasks']==6
    assert c['token_file']==str(key) and c['projects']==old['projects']
    assert c['state_dir']==old['state_dir'] and c['controller_directory']==str(config.parent)
    assert c['controller_project_id'] is None
    assert json.loads((state/'state.json').read_text())['history']==[{'run_id':'old'}]
    s=json.loads(schedule.read_text());assert s['automation_id']=='existing-cron'
    assert s['targetThreadId']=='single-controller' and s['kind']=='heartbeat'
    assert s['status']==('PAUSED' if paused else 'ACTIVE')
    assert s['projectId'] is None
    assert key.read_text()=='private-test-value'


@pytest.mark.parametrize('state,quarantine',[('running',True),('ready_to_submit',True),('lost',True)])
def test_resubscribe_refuses_occupied_runtime(update_subscription,state,quarantine):
    m,key,manifest,_,mapping,first=update_subscription
    c=json.loads(Path(first['config']).read_text());p=Path(c['state_dir']);p.mkdir(parents=True)
    (p/'state.json').write_text(json.dumps({'schema':1,'jobs':{'task':{'state':state,'quarantined':quarantine}}}))
    with pytest.raises(m.SetupError,match='UPDATE_TASKS_ACTIVE'):
        m.install(manifest['base_url']+'/agent-subscription','成员甲',key,Path(first['installed']).parent,mapping,update=True)
    assert Path(first['installed'],'SKILL.md').read_text()=='one'


def test_resubscribe_identity_conflict_does_not_replace_files(update_subscription):
    m,key,manifest,profile,mapping,first=update_subscription;profile['credential_id']='other-key'
    with pytest.raises(m.SetupError,match='INSTALL_IDENTITY_CONFLICT'):
        m.install(manifest['base_url']+'/agent-subscription','成员甲',key,Path(first['installed']).parent,mapping,update=True)
    assert Path(first['installed'],'SKILL.md').read_text()=='one'


def test_resubscribe_obeys_runner_lock(update_subscription):
    from task_center.agent_runner.runner import state_lock
    m,key,manifest,_,mapping,first=update_subscription
    c=json.loads(Path(first['config']).read_text())
    with state_lock(c['state_dir']):
        with pytest.raises(m.SetupError,match='RUNNER_BUSY'):
            m.install(manifest['base_url']+'/agent-subscription','成员甲',key,Path(first['installed']).parent,mapping,update=True)
    assert Path(first['installed'],'SKILL.md').read_text()=='one'


def test_resubscribe_never_exposes_missing_install_or_new_lock(update_subscription,monkeypatch):
    from task_center.agent_runner.runner import state_lock,RunnerError
    m,key,manifest,_,mapping,first=update_subscription
    target=Path(first['installed']);c=json.loads(Path(first['config']).read_text())
    original=m.atomic_exchange
    def verify_exchange(left,right):
        assert target.is_dir() and (target/'SKILL.md').is_file()
        original(left,right)
        assert target.is_dir() and (target/'SKILL.md').is_file()
        with pytest.raises(RunnerError,match='RUNNER_BUSY'):
            with state_lock(c['state_dir']):pass
    monkeypatch.setattr(m,'atomic_exchange',verify_exchange)
    assert m.install(manifest['base_url']+'/agent-subscription','成员甲',key,target.parent,mapping,update=True)['updated']


@pytest.mark.parametrize('client',['claude','codebuddy'])
def test_cli_update_keeps_client_and_never_replaces_running_supervisor(update_subscription,tmp_path,client):
    m,key,manifest,_,_,_ = update_subscription
    args = (manifest['base_url']+'/agent-subscription','成员甲',key,tmp_path/client,{'p1':{'directory':str(tmp_path)}})
    first = m.install(*args,client=client)
    config = json.loads(Path(first['config']).read_bytes())
    state = Path(config['state_dir'])
    state.mkdir()
    with (state/'controller.lock').open('a') as controller:
        m.lock_runner(controller)
        with pytest.raises(m.SetupError,match='SUPERVISOR_RUNNING'):
            m.install(*args,update=True)
    with pytest.raises(m.SetupError,match='CLIENT_CONFLICT'):
        m.install(*args,update=True,client='codex')
    updated = m.install(*args,update=True)
    assert updated['status']=='ACTIVE' and updated['schedule_action']=='restart_supervisor'
    assert json.loads(Path(updated['schedule']).read_bytes())['client']==client


def test_agent_subscription_needs_no_project_list_or_git_url(tmp_path):
    m=module()
    key,manifest,profile=resources(tmp_path)
    profile['projects']=[{'id':'p1','git_url':None}]
    cfg=m.personal_config(manifest,profile,'成员甲',key,tmp_path/'installed',{})
    assert cfg['projects']=={}
    prompt=m.schedule_descriptor(cfg,tmp_path/'config.json',tmp_path/'installed')['prompt']
    assert '--projects-stdin' in prompt and 'project_requests' in prompt and 'list_projects' in prompt
