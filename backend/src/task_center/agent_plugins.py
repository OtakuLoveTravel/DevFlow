"""Build reproducible, credential-free releases for interactive plugin subscriptions."""
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from task_center.plugin_signing import signature, sign_manifest

ROOT = Path(__file__).resolve().parents[3] / 'plugins'
CLIENTS = {'codex.zip': 'codex', 'claude.mcpb': 'claude',
           'codebuddy-ide.zip': 'codebuddy-ide', 'codebuddy.zip': 'codebuddy', 'cursor.zip': 'cursor'}
LABELS = {'codex': 'Codex', 'claude': 'Claude Desktop', 'codebuddy-ide': 'CodeBuddy IDE',
          'codebuddy': 'CodeBuddy Code CLI', 'cursor': 'Cursor（实验性本地 MCP）'}
VERSION = '2.1.12'


def plugin_origin(base_url: str) -> str:
    url = urlsplit(base_url)
    if not url.hostname or not re.fullmatch(
        r'https?://(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:]+\])(?::[0-9]+)?', base_url
    ):
        raise ValueError('PLUGIN_ORIGIN_INVALID')
    base = f'{url.scheme}://{url.netloc.lower()}'
    if (url.scheme, url.port) in {('https', 443), ('http', 80)}:
        base = base.rsplit(':', 1)[0]
    return base


def _source(name):
    return (ROOT / name).read_text(encoding='utf-8')


def _package(client: str, base: str) -> dict[str, str]:
    prefix = '' if client == 'claude' else 'plugins/devflow/'
    instructions = _source('instructions.md').replace('@BASE@', base)
    if client == 'codex':
        instructions = _source('codex-relay.md').replace('@BASE@', base) + '\n' + instructions
    else:
        instructions += (
            '\n本连接不支持 Codex 自动接力。仅按工具清单和单项授权操作。没有卡片时用文字回答并提供工作台链接。\n'
            'Reply in the user’s language. Use get_workbench when available. On older connections, '
            'use list_my_tasks only if offered. Without cards, summarize task number, title, status, due date '
            f'and next step in text. [Open DevFlow]({base}/automation). '
            'Never claim automatically or start successor sessions. Ask the user to confirm task actions in DevFlow.\n')
    files = {
        prefix + 'skills/devflow/references/delivery-review.md': (
            ROOT.parent/'skills/devflow-task-worker/references/delivery-review.md').read_text(encoding='utf-8'),
        prefix + 'platform.json': {'client': client, 'base_url': base},
        prefix + 'bridge.cjs': _source('bridge.cjs'),
        prefix + 'pairing.cjs': _source('pairing.cjs'),
        prefix + 'approval.cjs': _source('approval.cjs'),
        prefix + 'NativeApproval.swift': _source('NativeApproval.swift'),
        prefix + 'upload.cjs': _source('upload.cjs'),
        prefix + 'instructions.md': instructions,
    }
    manifest = dict(name='devflow', version=VERSION, description='按账号权限管理 DevFlow 任务、团队、项目、客户、Git 和实施',
                    author={'name': 'DevFlow'})
    if client != 'codex':
        manifest['description'] += ' · View and manage your DevFlow tasks'
    if client == 'claude':
        files['manifest.json'] = {
            **manifest, 'manifest_version': '0.3', 'display_name': 'DevFlow',
            'long_description': f'连接 {base}。首次启用会打开 DevFlow 授权页。核对设备码并选择授权范围，无需输入密钥。 Verify the device code and choose permissions in the browser. No key is needed.',
            'tools_generated': True,
            'server': {'type': 'node', 'entry_point': 'bridge.cjs', 'mcp_config': {
                'command': 'node', 'args': ['${__dirname}/bridge.cjs']}},
        }
        install = '用 Claude Desktop 打开下载的 .mcpb 并确认安装。也可以在扩展设置中选择该文件。'
    else:
        if client not in ('codebuddy-ide', 'cursor'):
            codex = client == 'codex'
            server = ({'command': 'node', 'args': ['bridge.cjs'], 'cwd': '.'} if codex else
                      {'command': 'node', 'args': ['${CODEBUDDY_PLUGIN_ROOT}/bridge.cjs']})
            files[prefix + '.mcp.json'] = {'mcpServers': {'devflow': server}}
            files[prefix + f'.{client}-plugin/plugin.json'] = {
                **manifest, 'skills': './skills/', 'mcpServers': './.mcp.json'}
            files[prefix + 'skills/devflow/SKILL.md'] = (
                '---\nname: devflow\ndescription: 按账号权限管理 DevFlow 任务、团队、项目、客户、Git 和实施，打开工作台。\n---\n\n' + instructions)
            if codex:
                files[prefix + '.codex-plugin/plugin.json']['interface'] = {
                    'displayName':'DevFlow', 'developerName':'DevFlow', 'category':'Productivity',
                    'shortDescription':'任务、项目、团队和实施管理',
                    'longDescription':'按账号权限操作 DevFlow，查看任务和工位，管理项目、客户、分支与实施。自动接力按任务授权。',
                    'websiteURL':base + '/automation?relay=1', 'brandColor':'#176955',
                    'defaultPrompt':['用 DevFlow 打开虚拟办公室和效率工具入口',
                                     '用 DevFlow 查看我的任务和正在执行的会话',
                                     '用 DevFlow 引导我为一项任务授权 Codex 自动接力']}
                files['.agents/plugins/marketplace.json'] = {
                    'name': 'devflow-local', 'interface': {'displayName': 'DevFlow'},
                    'plugins': [{'name': 'devflow', 'source': {'source': 'local', 'path': './plugins/devflow'},
                                 'policy': {'installation': 'AVAILABLE', 'authentication': 'ON_INSTALL'},
                                 'category': 'Productivity'}]}
            else:
                files['.codebuddy-plugin/marketplace.json'] = {
                    'name': 'devflow-local', 'owner': {'name': 'DevFlow'},
                    'plugins': [{'name': 'devflow', 'version':VERSION, 'source': './plugins/devflow',
                                 'description': manifest['description']}]}
        files['setup.cjs'] = _source('setup.cjs')
        files['install.cjs'] = _source('install.cjs')
        files['install.command'] = _source('install.command')
        files['install.cmd'] = _source('install.cmd').replace('\n', '\r\n')
        install = ('需 Node.js 18 及以上版本。解压后在 macOS 或 Linux 运行 install.command，'
                   '在 Windows 运行 install.cmd，或在解压目录执行 node install.cjs。'
                   '请保留宿主要求的确认步骤。再次运行可更新已托管的同源插件。')
    if client in ('cursor', 'codebuddy-ide'):
        install += '断开设备并退出宿主后，在解压目录运行 node install.cjs --unregister 取消本机注册。'
    if client == 'cursor':
        install += ('注册到 ~/.cursor/mcp.json，保留其他服务。实机兼容性待验证，不提供后台执行。'
                    '卸载时先在平台断开设备，再从 mcpServers 中仅移除本安装器注册的 devflow 项。')
    relay_note = ('在已配对的 Codex 项目询问「用 DevFlow 无人值守接力处理指定任务」。'
                  '仅本人为该任务单独确认有效期和次数后才允许自动领取和创建后继会话。'
                  if client == 'codex' else '插件不会自动领取任务。')
    files['README.md'] = f'''# DevFlow · {LABELS[client]} {VERSION}

插件来源为 {base}。仅从可信平台安装。HTTP 会明文传输凭证，仅在可接受风险的可信内网使用。

{install}

首次连接时核对设备码。按项目授权默认只读。勾选「按本人账号使用平台」后，插件可按你的当前权限操作所有业务模块。授权有效期 90 天，无需粘贴密钥。

连接后可询问「打开我的任务」，或访问 {base}/automation 。{relay_note}断开时在平台吊销对应凭证，并在宿主卸载插件。
'''
    if client != 'codex':
        install_en = {
            'claude': 'Open the .mcpb in Claude Desktop and confirm installation.',
            'cursor': 'Experimental local MCP for Cursor. No background execution. Restart Cursor after installation.',
            'codebuddy-ide': 'Restart CodeBuddy IDE after installation. The optional sidebar uses the same pairing.',
            'codebuddy': 'Start CodeBuddy Code CLI in a new session. Use the text view if cards are unavailable.',
        }
        files['README.md'] += f'''
## Getting started

{install_en[client]} Verify the source at {base}. Use HTTPS outside trusted local networks.
Open DevFlow in the client. If no browser opens, ask for connect_devflow. Check the device code, choose projects and confirm only the access you need. Never paste keys in chat.
Ask "Show my tasks". If cards are unavailable, ask for a text summary or open {base}/automation.
This connection cannot start automatic handoffs. To disconnect, revoke this device in DevFlow before removing the plugin.
'''
    contents = {name: json.dumps(value, ensure_ascii=False, indent=2) if isinstance(value, dict) else value
                for name, value in files.items()}
    proof = signature({'format':'devflow-files-v1', 'client':client, 'version':VERSION, 'base_url':base,
        'files':{name:hashlib.sha256(data.encode()).hexdigest() for name,data in contents.items()}})
    contents['devflow-signature.json'] = json.dumps(proof, sort_keys=True)
    return contents


def plugin_bytes(name: str, base_url: str) -> bytes:
    if name not in CLIENTS:
        raise ValueError('PLUGIN_NOT_FOUND')
    files = _package(CLIENTS[name], plugin_origin(base_url))
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for path, content in sorted(files.items()):
            entry = zipfile.ZipInfo(path, (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (0o100755 if path == 'install.command' else 0o100644) << 16
            archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def installer_bytes(client: str, base_url: str) -> bytes:
    if client not in LABELS or client == 'claude':
        raise ValueError('PLUGIN_NOT_FOUND')
    files = _package(client, plugin_origin(base_url))
    return _source('bootstrap.cjs').replace('__DEVFLOW_PACKAGE__', json.dumps(files, sort_keys=True)).encode()


def install_command(url: str, sha: str) -> str:
    # ASCII only, no shell expansion. Never execute an unverified response, even on a redirect.
    return (
        'node -e "'
        f"fetch('{url}',{{redirect:'error',signal:AbortSignal.timeout(30000)}})"
        ".then(async r=>{const b=Buffer.from(await r.arrayBuffer());"
        f"if(r.ok&&require('crypto').createHash('sha256').update(b).digest('hex')==='{sha}')"
        "require('child_process').execFileSync(process.execPath,['-'],{input:b,stdio:['pipe','inherit','inherit']});"
        "else throw Error('DevFlow checksum mismatch')})"
        ".catch(e=>{console.error(e.message);process.exitCode=1})\""
    )


def workbench_vsix(base_url: str) -> bytes:
    from task_center.codebuddy_sidecar import build
    page = Path(__file__).parent/'entrypoints/mcp/workbench-v2.html'
    return build(ROOT,plugin_origin(base_url),VERSION,page.read_text(encoding='utf-8'))


def release(name: str, base_url: str) -> dict:
    base = plugin_origin(base_url)
    client = CLIENTS[name]
    root = base + '/agent-subscription/plugins/'
    url = root + name
    skill_url = root + client + '/SKILL.md'
    installer = root + client + '/install.cjs' if client != 'claude' else None
    package_sha = hashlib.sha256(plugin_bytes(name, base)).hexdigest()
    installer_sha = hashlib.sha256(installer_bytes(client, base)).hexdigest() if installer else None
    command = install_command(installer, installer_sha) if installer else ''
    prompt = (f'请为本机 {LABELS[client]} 安装或更新 DevFlow 插件，安装说明见 {skill_url} 。'
              f'从同源获取并核对 {VERSION} 安装文件 SHA-256 {installer_sha or package_sha}，拒绝重定向。'
              '仅注册插件。由我本人核对设备码并授权。不要读取或发送密钥，不启用后台执行。')
    extras = {}
    if client == 'codebuddy-ide':
        extras['sidecar'] = sign_manifest(dict(name='workbench.vsix', version=VERSION,
            url=root + client + '/workbench.vsix', sha256=hashlib.sha256(workbench_vsix(base)).hexdigest()))
    return sign_manifest(dict(client=client, name=name, version=VERSION, publisher='DevFlow',
                channel='experimental' if client == 'cursor' else 'stable',
                supported_os=['macos', 'windows'] if client == 'claude' else ['macos','windows','linux'],
                architecture='any', minimum_service_version='0029', url=url, sha256=package_sha,
                subscription_url=skill_url, installer_url=installer, installer_sha256=installer_sha,
                prompt=prompt, command=command, windows_command=command,
                signature_url=root + client + '/signature.json', **extras))


def subscription_skill(client: str, base_url: str) -> str:
    name = next(name for name, platform in CLIENTS.items() if platform == client)
    item = release(name, base_url)
    if client == 'claude':
        step = f"请使用 Claude Desktop 打开 [DevFlow 扩展]({item['url']})，由本人确认安装。"
    else:
        step = f"""在本机检查 Node.js 18 或更高版本与对应宿主是否可用。使用下面的命令安装，它只执行摘要匹配的同源安装文件。若传输或校验失败，请重新打开平台核对版本和来源。

```bash
{item['command']}
```

也可下载[完整安装包]({item['url']})，校验后解压并执行 node install.cjs。"""
    return f"""---
name: devflow-install-{client}
description: 在本机为 {LABELS[client]} 安装或更新用户指定平台的 DevFlow 插件。
---

# DevFlow {item['version']} · {LABELS[client]}

安装前核对用户指定的平台来源、客户端及下列摘要。只信任同源链接，拒绝重定向。内网 HTTP 不加密，需由本人确认来源可信。要求的摘要不匹配时停止并回到「插件与设备」重新复制安装指令。

- 安装文件：{item['installer_url'] or item['url']}
- 安装文件 SHA-256：`{item['installer_sha256'] or item['sha256']}`
- 插件包 SHA-256：`{item['sha256']}`
- Ed25519 签名：[分离签名]({item['signature_url']})，公钥 SHA-256 指纹 `{item['signature']['fingerprint']}`。首次安装须通过可信渠道核对指纹。

{step}

安装后用户本人核对浏览器和客户端的设备码，选择项目授权。不要代替用户登录、授权或查看密钥。安装和连接分别核实。只注册交互插件，不创建后台任务或自动执行器。已授权后使用 get_workbench 查看我的任务。
"""
