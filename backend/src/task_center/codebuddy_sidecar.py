"""Deterministic VSIX. The webview is bundled locally and cannot request arbitrary resources."""
import io
import json
import zipfile
from pathlib import Path

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="zh-CN" Id="workbench" Version="{version}" Publisher="devflow"/>
    <DisplayName>DevFlow 工作台</DisplayName>
    <Description xml:space="preserve">在侧栏查看、新建和处理本人获授权的任务。</Description>
    <Categories>Other</Categories>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.100.0"/>
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="ui"/>
      <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true"/>
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
  </Assets>
</PackageManifest>
"""

TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="json" ContentType="application/json"/>
  <Default Extension="cjs" ContentType="application/javascript"/>
  <Default Extension="vsixmanifest" ContentType="text/xml"/>
  <Default Extension="svg" ContentType="image/svg+xml"/>
  <Default Extension="html" ContentType="text/html"/>
</Types>
"""

ICON = """<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
<g fill="none" stroke="#c5c5c5" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
<rect x="3" y="3" width="18" height="18" rx="3"/>
<path d="m6.5 9 1.4 1.4 2.8-3M13 9h4M6.5 15l1.4 1.4 2.8-3M13 15h4"/>
</g></svg>"""


def build(root: Path, base: str, version: str, template: str) -> bytes:
    from .entrypoints.mcp.platform_catalog import PAGES

    package = dict(name='workbench', publisher='devflow', version=version,
                   displayName='DevFlow 工作台', description='在侧栏查看、新建和处理本人获授权的任务。',
                   main='./sidecar.cjs', engines={'vscode':'^1.100.0'}, extensionKind=['ui'],
                   activationEvents=['onView:devflow.tasks','onCommand:devflow.refresh'],
                   capabilities={'untrustedWorkspaces':{'supported':False}},
                   contributes={
                       'viewsContainers':{'activitybar':[{'id':'devflow','title':'DevFlow','icon':'icon.svg'}]},
                       'views':{'devflow':[{'id':'devflow.tasks','name':'我的任务','type':'webview'}]},
                       'commands':[{'command':'devflow.refresh','title':'DevFlow 刷新工作台','icon':'$(refresh)'}],
                       'menus':{'view/title':[{'command':'devflow.refresh','when':'view == devflow.tasks',
                                               'group':'navigation'}]}})
    files = {
        '[Content_Types].xml':TYPES,
        'extension.vsixmanifest':MANIFEST.format(version=version),
        'extension/package.json':json.dumps(package,ensure_ascii=False),
        'extension/icon.svg':ICON,
        'extension/sidecar.cjs':(root/'sidecar.cjs').read_text(encoding='utf-8'),
        'extension/platform.json':json.dumps({'client':'codebuddy-ide','base_url':base,'paths':list(PAGES)}),
        'extension/pairing.cjs':(root/'pairing.cjs').read_text(encoding='utf-8'),
        'extension/upload.cjs':(root/'upload.cjs').read_text(encoding='utf-8'),
        'extension/workbench.html':template,
        'extension/platform.html':(Path(__file__).parent/'entrypoints/mcp/platform.html').read_text(encoding='utf-8'),
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output,'w') as archive:
        for name,content in sorted(files.items()):
            entry = zipfile.ZipInfo(name, (2026,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()
