"""Read-only help for this server's plugin release. No device identifiers or uploaded diagnostics."""
import re
from html import escape

from fastapi.responses import HTMLResponse

from task_center.agent_plugins import CLIENTS, VERSION
from task_center.devices import device_for, public_device
from task_center.i18n import negotiate

HELP = '/api/v1/integrations/help'


def capabilities(db, credential, actor):
    device = device_for(db, credential)
    connection = None
    if device:
        status = public_device(device, credential)
        connection = dict(client=device.client if device.client in CLIENTS.values() else None,
                          reported_version=device.version if re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}', device.version) else None,
                          online=status['online'], paused=device.paused)
    result = dict(plugin_version=VERSION, connection=connection, credential={'expires_at':credential.expires_at},
                  help=HELP, feedback=HELP+'#feedback',
                  limits=HELP+'#limits', installations='/feature-01')
    from task_center.native_approval import enrolled
    result['native_approval']=enrolled(db,credential)
    if actor.role == 'admin' and credential.created_by == actor.id and 'tasks:manage' in actor.scopes:
        result['operations'] = dict(web='/settings?tab=operations', organization='/organization',
                                    browser_confirmation_required=True)
    return result


def guide(request):
    language = request.query_params.get('lang')
    if language not in ('zh-CN', 'en-US'):
        language = negotiate(request.headers.get('accept-language', ''))
    en = language == 'en-US'
    title = 'Plugin help' if en else '插件帮助'
    body = """
<h2>Connect your client</h2>
<p>Choose Codex, Claude Desktop, CodeBuddy IDE, CodeBuddy CLI or Cursor in
<a href="/feature-01">Plugin setup</a>. Check the download source and version. Sign in with your own
account, review the project scope and approve pairing. If the connection is missing, refresh the tool list
and check the last reported version in the device list.</p>
<h2 id="limits">What can this client do?</h2>
<p>Ask for <code>get_integration_capabilities</code> to see the tools granted to this connection.
The available package version can differ from the last version reported by your device.
Cursor is experimental and limited to queries and optional drafts. Automatic handoff requires a supported
Codex session and explicit approval. If cards are unavailable, use text results or <a href="/automation">open DevFlow</a>.</p>
<h2 id="feedback">Report a problem</h2>
<p>Copy the checklist below to your team administrator. This page sends no feedback. Omit keys, account
information, conversation text, workspace paths and customer data.</p>
<pre>Client and version / OS / plugin version
Time and time zone
Steps with sample data
Expected and observed results
Impact and error code</pre>
""" if en else """
<h2>连接客户端</h2>
<p>在<a href="/feature-01">安装插件</a>选择 Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy CLI 或 Cursor。
核对下载来源和版本，登录本人账号，确认项目范围后再配对。看不到连接时，刷新客户端工具列表并在设备列表检查最近上报版本。</p>
<h2 id="limits">这个客户端能做什么？</h2>
<p>让客户端调用 <code>get_integration_capabilities</code> 查看本次连接获准使用的工具。服务器提供的安装包可能与设备最近上报的版本不同。
Cursor 处于试验阶段，只支持查询与可选草稿。自动接力需要受支持的 Codex 会话和本人授权。
宿主无法显示卡片时，可阅读文本结果或<a href="/automation">打开智能订阅</a>。</p>
<h2 id="feedback">反馈问题</h2>
<p>复制以下清单，交给团队管理员。本页不会发送反馈。请去掉密钥、账号、对话原文、工作区路径和客户资料。</p>
<pre>客户端与版本、操作系统、插件版本
发生时间和时区
使用示例数据的复现步骤
预期结果与实际表现
影响范围与错误码</pre>
"""
    return HTMLResponse(f"""<!doctype html><html lang="{language}"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>DevFlow · {title}</title>
<style>body{{max-width:680px;margin:4vh auto;padding:0 20px;color:#1d302c;font:15px/1.7 system-ui;overflow-wrap:anywhere}}
h1{{font-size:22px}}h2{{font-size:17px;margin:25px 0 0}}a{{color:#166553}}pre{{white-space:pre-wrap;padding:12px;border:1px solid #dfe7e4;border-radius:6px}}</style>
<main><a href="/feature-01">{'← Back to connections' if en else '← 返回插件连接'}</a><h1>{title} · DevFlow {escape(VERSION)}</h1>{body}</main></html>""",
                        headers={'Vary':'Accept-Language', 'Content-Language':language,
                                 'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'"})
