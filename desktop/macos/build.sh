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
python3 origin.py "$origin" "$app/Contents/Info.plist"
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
