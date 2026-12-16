#!/bin/bash
# 本机按指定服务构建。不会创建后台服务，不接触 Codex 配对文件。
set -euo pipefail
cd "$(dirname "$0")"
origin="${1:-http://127.0.0.1:8000}"
target="$PWD/dist/DevFlow.app"
mkdir -p dist ../../.agent-tmp/devflow-macos
stage="$(mktemp -d "$PWD/../../.agent-tmp/devflow-macos/app-XXXXXXXX")"
app="$stage/DevFlow.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$stage/AppIcon.iconset"
python3 - "$origin" "$app/Contents/Info.plist" <<'PY'
import plistlib, re, sys
from urllib.parse import urlsplit
origin, target=sys.argv[1:]
url=urlsplit(origin)
if not re.fullmatch(r'(?:http://(?:127\.0\.0\.1|localhost)|https://[a-zA-Z0-9.-]+)(?::[0-9]+)?',origin) or url.port==0:
    raise SystemExit('请使用 HTTPS 服务地址，或本机 http://127.0.0.1:端口，不带路径')
settings=dict(CFBundleDisplayName='DevFlow',CFBundleName='DevFlow',CFBundleIdentifier='org.devflow.workspace.mac',
    CFBundleVersion='8',CFBundleShortVersionString='1.1.5',CFBundleLocalizations=['zh-Hans','en'],CFBundleExecutable='DevFlow',
    CFBundlePackageType='APPL',CFBundleIconFile='DevFlow.icns',LSMinimumSystemVersion='13.0',
    NSPrincipalClass='NSApplication',NSHighResolutionCapable=True,DevFlowOrigin=origin,
    NSAppTransportSecurity={'NSAllowsLocalNetworking':True},
    CFBundleURLTypes=[dict(CFBundleURLName='org.devflow.workspace.mac',CFBundleURLSchemes=['devflow'])])
with open(target,'wb') as out:
    plistlib.dump(settings,out)
PY
cache="$PWD/../../.agent-tmp/devflow-macos/module-cache"
xcrun swiftc -parse-as-library -target "$(uname -m)-apple-macosx13.0" -module-cache-path "$cache" DevFlow.swift Reconnect.swift -o "$app/Contents/MacOS/DevFlow"
xcrun swift -module-cache-path "$cache" Icon.swift "$stage/AppIcon.iconset"
iconutil -c icns "$stage/AppIcon.iconset" -o "$app/Contents/Resources/DevFlow.icns"
codesign --force --sign - "$app"
codesign --verify --strict "$app"
if [[ -e "$target" ]]; then
    [[ ! -L "$target" && "$(plutil -extract CFBundleIdentifier raw "$target/Contents/Info.plist")" == org.devflow.workspace.mac ]]
    mv "$target" "$stage/previous.app"
fi
mv "$app" "$target"
version="$(plutil -extract CFBundleShortVersionString raw "$target/Contents/Info.plist")"
archive="DevFlow-macOS-$(uname -m)-$version.zip"
ditto -c -k --sequesterRsrc --keepParent "$target" "$stage/$archive"
(cd "$stage" && shasum -a 256 "$archive" > SHA256SUMS.txt)
mv "$stage/$archive" "$PWD/dist/$archive"
mv "$stage/SHA256SUMS.txt" "$PWD/dist/SHA256SUMS.txt"
printf '%s\n' "$target" "$PWD/dist/$archive"
