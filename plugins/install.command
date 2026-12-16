#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v node >/dev/null 2>&1; then
  PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
  export PATH
fi
if ! command -v node >/dev/null 2>&1; then
  echo '安装需要 Node.js 18 或更高版本，请在安装 Node 后重试。' >&2
  exit 1
fi
exec node ./install.cjs
