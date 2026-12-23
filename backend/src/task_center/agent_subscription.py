"""Public, secret-free Agent bootstrap and individually authenticated profile."""
from __future__ import annotations

import hashlib
import io
import os
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, RedirectResponse
from task_center.agent_plugins import CLIENTS as PLUGINS, LABELS, VERSION, installer_bytes, plugin_bytes, plugin_origin, release, subscription_skill
from sqlalchemy import select

from task_center.core.database import get_db
from task_center.core.errors import AppError
from task_center.entrypoints.mcp.server import bearer
from task_center.entrypoints.mcp.service import authenticate, ensure_scope, _credential_projects
from task_center.models import Project, User, UserWorkspace
from task_center.plugin_signing import sign_manifest

router = APIRouter(tags=['Agent 订阅'])
ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT/'skills/devflow-subscription'


def public_base():
    value = (os.getenv('TASK_CENTER_PUBLIC_URL') or 'http://127.0.0.1:8000').rstrip('/')
    url = urlsplit(value)
    if url.scheme not in {'http','https'} or not url.hostname or url.username or url.password or url.query or url.fragment or url.path:
        raise AppError('SUBSCRIPTION_URL_INVALID','请配置不含路径或凭证的平台公开地址',503)
    return value


def bootstrap_bytes():
    source = (SKILL/'scripts/subscribe.py').read_bytes()
    start = source.index(b'# BEGIN portable import')
    end = source.index(b'# END portable import') + len(b'# END portable import')
    helper = (ROOT/'backend/src/task_center/agent_runner/portable.py').read_bytes()
    return source[:start] + helper + source[end:]


def bundle_bytes():
    # Explicit allowlist: never archive runtime directories, settings or credentials.
    files = {p: 'devflow-subscription/'+p.relative_to(SKILL).as_posix() for p in [SKILL/'SKILL.md', SKILL/'agents/openai.yaml', SKILL/'scripts/subscribe.py']}
    for p in (ROOT/'backend/src/task_center/agent_runner').glob('*.py'):
        files[p] = 'devflow-subscription/runtime/backend/src/task_center/agent_runner/'+p.name
    for name in ('codex_runner.py','codex_supervisor.py','devflow_worker.py'):
        files[ROOT/'scripts'/name] = 'devflow-subscription/runtime/scripts/'+name
    files[SKILL/'scripts/install_worker_skill.py']='devflow-subscription/scripts/install_worker_skill.py'
    files[SKILL/'scripts/setup_client.py']='devflow-subscription/scripts/setup_client.py'
    files[SKILL/'scripts/check_client.py']='devflow-subscription/scripts/check_client.py'
    for name in ('SKILL.md','references/result.md','references/delivery-review.md','scripts/context.py'):
        files[ROOT/'skills/devflow-task-worker'/name]='devflow-subscription/worker-skill/'+name
    output = io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for path,name in sorted(files.items(), key=lambda pair:pair[1]):
            info = zipfile.ZipInfo(name,(2026,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            archive.writestr(info,bootstrap_bytes() if path==SKILL/'scripts/subscribe.py' else path.read_bytes())
        info=zipfile.ZipInfo('devflow-subscription/worker-skill/scripts/worker.py',(2026,1,1,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
        archive.writestr(info,(ROOT/'backend/src/task_center/agent_runner/worker.py').read_bytes())
        info = zipfile.ZipInfo('devflow-subscription/runtime/requirements.txt',(2026,1,1,0,0,0))
        info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
        archive.writestr(info,'mcp>=2.3,<3\n')
    return output.getvalue()


@router.get('/agent-subscription')
@router.get('/agent-subscription/',include_in_schema=False)
def subscription():
    base = public_base()
    skill = (SKILL/'SKILL.md').read_bytes()
    package = bundle_bytes()
    bootstrap = bootstrap_bytes()
    return {'schema_version':1,'name':'DevFlow 个人智能体订阅','base_url':base,
        'mcp_url':base+'/mcp','profile_url':base+'/api/v1/agent-subscription/profile',
        'skill_url':base+'/agent-subscription/SKILL.md','skill_sha256':hashlib.sha256(skill).hexdigest(),
        'bundle_url':base+'/agent-subscription/bundle.zip','bundle_sha256':hashlib.sha256(package).hexdigest(),
        'bootstrap_url':base+'/agent-subscription/subscribe.py','bootstrap_sha256':hashlib.sha256(bootstrap).hexdigest(),
        'plugin_subscription':{'manifest_url':base+'/agent-subscription/v2/manifest.json',
                               'install_url':base+'/install',
                               'clients':{client:base+'/agent-subscription/plugins/'+client+'/SKILL.md' for client in LABELS}},
        'setup_fields':['account_name','personal_agent_key'],
        'clients':{'codex':'heartbeat','claude':'local_supervisor','codebuddy':'local_supervisor'},
        'task_policy':{'personal_execution_only':True,'human_ai_confirmation_required':True,'confirmation_scope':'task_and_user','instructions_field':'ai_instructions','unconfirmed_tasks_excluded':True},
        'schedule':{'status':'ACTIVE','kind':'heartbeat','single_controller_thread':True,'scan_interval_seconds':1800,'supervise_interval_seconds':60,'progress_interval_seconds':1800,'max_parallel_tasks':6,'max_parallel_code':1,'rework':'original_or_new_project_thread','workspace':'personal_task_directory','reconcile_local_completion':True,'worker_protocol':'local-files-v1','scan_project_bound':False,'worker_instructions':'skill'},
        'instructions':(
            '只安装插件时，在 plugin_subscription 中选择客户端，不启动后台执行。'
            '用户要求后台订阅时，先下载并校验同源 skill_url 和 bootstrap_url。'
            '用 --client 指定 codex、claude 或 codebuddy，使用本人独立凭证文件。'
            '首次订阅自动安装依赖、自检并注册本机服务，立即启用并扫描。更新用原目录和 --update，保留启停状态。'
            'Codex 复用唯一心跳，Claude Code 和 CodeBuddy Code 按各自的 schedule.json 运行本机监督服务。'
            '用 check_client.py 核验首轮扫描。按本人授权任务的工作区自动识别项目，无需预先导入。')}


@router.get('/agent-subscription/SKILL.md')
def skill_document():
    return Response((SKILL/'SKILL.md').read_bytes(),media_type='text/markdown',headers={'Cache-Control':'no-cache'})


@router.get('/agent-subscription/bundle.zip')
def skill_bundle():
    data = bundle_bytes()
    return Response(data,media_type='application/zip',headers={'ETag':'"'+hashlib.sha256(data).hexdigest()+'"','Cache-Control':'no-cache','Content-Disposition':'attachment; filename="devflow-subscription.zip"'})


@router.get('/agent-subscription/subscribe.py')
def subscription_bootstrap():
    return Response(bootstrap_bytes(),media_type='text/plain',headers={'Cache-Control':'no-cache'})


@router.get('/api/v1/agent-subscription/profile')
def subscription_profile(request:Request, db=Depends(get_db)):
    credential,actor = authenticate(db,bearer(request.headers))
    ensure_scope(credential,'tasks:read')
    supplied = unquote(request.headers.get('x-agent-account','')).strip()
    if not supplied:
        raise AppError('ACCOUNT_NAME_REQUIRED','请提供本人账户名称（X-Agent-Account，UTF-8百分号编码）')
    if supplied != actor.name:
        raise AppError('ACCOUNT_KEY_MISMATCH','账户名称与Agent Key代表成员不一致',403)
    user = db.get(User,actor.id)
    allowed = sorted(_credential_projects(db,credential,user))
    projects = [{'id':p.id,'name':p.name,'git_url':p.git_url or ''} for p in db.scalars(select(Project).where(Project.id.in_(allowed)))]
    workspaces = [{'project_id':w.project_id,'customer_id':w.customer_id,'local_directory':w.local_directory} for w in db.scalars(select(UserWorkspace).where(UserWorkspace.user_id==actor.id,UserWorkspace.project_id.in_(allowed)))]
    return {'account_name':actor.name,'user_id':actor.id,'credential_id':credential.id,'credential_name':credential.name,
        'project_ids':allowed,'projects':projects,'workspaces':workspaces}


def _plugin_base():
    try:
        return plugin_origin(public_base())
    except ValueError:
        raise AppError('SUBSCRIPTION_URL_INVALID', '请检查公开平台地址', 503) from None


def _download(filename, data, mime):
    return Response(data, media_type=mime, headers={
        'Cache-Control': 'no-cache',
        'Content-Disposition': f'attachment; filename="devflow-{filename}"',
        'ETag': '"' + hashlib.sha256(data).hexdigest() + '"',
    })


@router.get('/install')
def install_page(client: str = 'codex'):
    if client not in LABELS:
        raise AppError('NOT_FOUND', '插件不存在', 404)
    return RedirectResponse('/automation?install=' + client, status_code=302)


@router.get('/agent-subscription/plugins/codebuddy-ide/workbench.vsix')
def plugin_workbench_sidecar():
    from task_center.agent_plugins import workbench_vsix
    return _download('workbench.vsix', workbench_vsix(_plugin_base()), 'application/vsix')


@router.get('/agent-subscription/plugins/codebuddy-ide/workbench.vsix.signature.json')
def sidecar_signature():
    return release('codebuddy-ide.zip', _plugin_base())['sidecar']['signature']


@router.get('/agent-subscription/plugins/{name}')
def download_plugin(name: str):
    if name not in PLUGINS:
        raise AppError('NOT_FOUND', '插件不存在', 404)
    return _download(name, plugin_bytes(name, _plugin_base()), 'application/zip')


@router.get('/agent-subscription/plugins/{client}/SKILL.md')
def install_guide(client: str):
    if client not in LABELS:
        raise AppError('NOT_FOUND', '插件不存在', 404)
    return Response(subscription_skill(client, _plugin_base()), media_type='text/markdown',
                    headers={'Cache-Control': 'no-cache'})


@router.get('/agent-subscription/plugins/{client}/signature.json')
def plugin_signature(client: str):
    name = next((name for name, value in PLUGINS.items() if value == client), None)
    if not name:
        raise AppError('NOT_FOUND', '插件不存在', 404)
    return release(name, _plugin_base())['signature']


@router.get('/agent-subscription/plugins/{client}/install.cjs')
def install_script(client: str):
    if client not in LABELS or client == 'claude':
        raise AppError('NOT_FOUND', '插件安装器不存在', 404)
    return _download(client + '-install.cjs', installer_bytes(client, _plugin_base()), 'application/octet-stream')


@router.get('/agent-subscription/v2/manifest.json')
def plugin_manifest():
    base = _plugin_base()
    return sign_manifest({'schema_version': 2, 'base_url': base, 'version': VERSION,
                          'mcp_url': base + '/mcp', 'workbench_url': base + '/automation',
                          'install_url': base + '/install',
                          'plugins': [release(name, base) for name in PLUGINS]})
