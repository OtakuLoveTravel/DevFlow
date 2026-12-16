# CodeBuddy CN 工作台离线安装验证

2026-12-16，macOS。本机 CodeBuddy CN 应用版本 4.12.4，应用内 CLI 帮助显示的编辑器版本为 1.106.1。合成包要求的编辑器版本为 `^1.100.0`。本记录只覆盖本地工作台 VSIX 的安装、发现与文件核对。其他版本及宿主的历史记录见[客户端矩阵](client-matrix.md)。

## 2.1.4 离线复验

2026-12-16，用同一台 Mac 的 CodeBuddy CN 4.12.4 和编辑器内核 1.106.1，在 `.agent-tmp/codebuddy-smoke/v214` 下重新创建用户数据、扩展和临时主目录。沿用下文系统断网与文件访问限制，未复用 2.1.3 的扩展目录。

| 步骤 | 结果 |
| --- | --- |
| 生成与复构 | 调用 [workbench_vsix](../../backend/src/task_center/agent_plugins.py) 生成指向 `https://example.invalid` 的 2.1.4 合成包。安装后再次生成，两个包逐字节一致 |
| 安装前 | 官方 CLI 在新目录执行 `--list-extensions --show-versions`，退出码 0 且列表为空 |
| 离线安装 | 从本地工作台 VSIX 安装，关闭更新、同步、遥测和依赖安装。退出码 0，输出 `Extension 'workbench.vsix' was successfully installed.` |
| 安装后 | 同一目录仅列出 `devflow.workbench@2.1.4`，退出码 0 |
| 安装内容 | 六项文件逐字节一致，package.json 仅多宿主的 `__metadata`。工作台 HTML 含 2.1.4 和连接状态渲染函数，侧栏脚本含新版帮助链接路径 |

2.1.4 合成包 SHA-256 为 `147543025ee463b08fbc0e624d67489c6c6df1f6e3ea86296cfa139db3113a6a`。这次验证只确认全新安装，未验证覆盖升级或侧栏激活。此前的版本单独记录如下。

## 2.1.3 历史结果

| 步骤 | 证据 |
| --- | --- |
| 官方入口 | 本机应用内 `Contents/Resources/app/bin/code` 通过 Electron 的 Node 模式调用 `out/cli.js`。核对 `--help` 和内置参数说明，支持指定用户数据、扩展目录、本地 VSIX、列表与版本 |
| 合成构建 | 使用[项目打包函数](../../backend/src/task_center/agent_plugins.py)及[工作台打包逻辑](../../backend/src/task_center/codebuddy_sidecar.py)，测试地址为保留的 `https://example.invalid`。生成两次 SHA-256 一致，见下文 |
| 安装前 | 隔离目录中运行 `--list-extensions --show-versions`，退出码 0，无输出 |
| 安装 | 本地 `--install-extension` 返回 `Extension 'workbench.vsix' was successfully installed.`，退出码 0 |
| 安装后 | 同一隔离目录仅列出 `devflow.workbench@2.1.3`，退出码 0 |
| 文件核对 | icon.svg、pairing.cjs、platform.json、sidecar.cjs、upload.cjs、workbench.html 六个文件与 ZIP 内原文逐字节一致。package.json 解析后仅增加宿主写入的 `__metadata` |

本次合成包 SHA-256 为 `8c5e23ffd4108dcaa1efb4d445984d3c221362c86a57cc9177d1a690103d4100`。服务地址、工作台页面或脚本改变后应重新生成并复测。

## 隔离条件和复验

本次使用仓库内新建的 `.agent-tmp/codebuddy-smoke`，与个人数据分离。系统沙箱禁止网络、真实用户目录读取和试验目录外的文件写入，另禁止访问钥匙串服务与 Launch Services。通过空环境启动，不继承远程 CLI 钩子、凭证、Node 选项和代理配置。显式设置临时 HOME、用户资料与扩展目录，同时禁用同步、遥测、更新和扩展依赖安装。本机默认受限环境不允许嵌套创建系统沙箱，改为直接在以下限制条件下单独执行每次官方 CLI 调用。若系统不能应用隔离策略，应停止验证。

在仓库根目录执行以下命令可使用全新临时目录复验。需要已安装本项目 Python 依赖及上述 macOS 应用。复验脚本不会清理其他目录或覆盖上次结果。

```bash
set -eu
mkdir -p .agent-tmp/codebuddy-smoke
root="$(mktemp -d "$PWD/.agent-tmp/codebuddy-smoke/run.XXXXXXXX")"
mkdir -p "$root"/{data,extensions,home,cache,config,tmp,db}
PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 TASK_CENTER_DATA_DIR="$root/db" PYTHONPATH=backend/src \
  .venv/bin/python - "$root" <<'PY'
from hashlib import sha256
from pathlib import Path
import sys
from task_center.agent_plugins import workbench_vsix
data = workbench_vsix("https://example.invalid")
(Path(sys.argv[1]) / "workbench.vsix").write_bytes(data)
print(sha256(data).hexdigest())
PY
(
  cd "$root"
  policy='(version 1)(allow default)(deny network*)(deny file-write*)
    (allow file-write* (subpath (param "TRIAL")) (literal "/dev/null"))
    (deny file-read* (subpath "/Users") (subpath "/private/var/folders") (subpath "/private/tmp"))
    (allow file-read* (subpath (param "TRIAL")))
    (deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.coreservices.launchservicesd"))'
  devflow_codebuddy_trial() {
    /usr/bin/sandbox-exec -D "TRIAL=$root" -p "$policy" /usr/bin/env -i \
      HOME="$root/home" CFFIXED_USER_HOME="$root/home" XDG_CONFIG_HOME="$root/config" \
      XDG_CACHE_HOME="$root/cache" TMPDIR="$root/tmp" PATH=/usr/bin:/bin LANG=en_US.UTF-8 \
      "/Applications/CodeBuddy CN.app/Contents/Resources/app/bin/code" \
      --user-data-dir "$root/data" --extensions-dir "$root/extensions" \
      --disable-updates --disable-telemetry --do-not-sync "$@"
  }
  devflow_codebuddy_trial --help
  devflow_codebuddy_trial --list-extensions --show-versions
  devflow_codebuddy_trial --do-not-include-pack-dependencies --install-extension "$root/workbench.vsix"
  devflow_codebuddy_trial --list-extensions --show-versions
)
```

本次没有打开 GUI、启动扩展、注册 MCP 服务、使用真实账号、配对、发送数据或连接外部主机。侧栏渲染、宿主交互、真实配对、授权撤销与任务处理仍需独立验收。没有验证商店发布、平台签名分发、Windows 版本及其他编辑器。
