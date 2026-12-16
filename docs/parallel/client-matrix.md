# DevFlow 多端 MCP 接入与回归

当前复核见[设计逐项验收表](design-audit.md)、[桌面工作台](../desktop.md)、[订阅状态](verification-subscription-ui.md)、[插件 2.1.4](verification-18.md)和 [Codex 两次真实会话演练](codex-native.md)。以下旧版本与阶段记录按当时的范围保留。

2026-12-16，基线 `3a79318` 加共享工作区改动。以下按[插件清单生成器](../../backend/src/task_center/agent_plugins.py)的 2.0.2 版本记录。四类宿主共五个包，发布通道与实机验收分开记录。

## 选择客户端

| 宿主与标识 | 本机安装入口 | 通道 | 可视组件与回退 | 受控操作 |
| --- | --- | --- | --- | --- |
| Codex `codex` | `codex.zip`，本地插件与 stdio MCP | stable | 工作台卡片待验，可读工具结果或打开网页 | 可选草稿、派发、对话处理 |
| Claude Desktop `claude` | `claude.mcpb`，桌面扩展安装 | stable | 卡片待验，可读工具结果或打开网页 | 可选草稿、派发、对话处理 |
| CodeBuddy IDE `codebuddy-ide` | `codebuddy-ide.zip`，注册到 `~/.codebuddy/mcp.json` | stable | 可选 `workbench.vsix` 待验，保留网页入口 | 可选草稿、派发、对话处理 |
| CodeBuddy Code CLI `codebuddy` | `codebuddy.zip`，本地插件市场 | stable | 优先读文本，需要图形界面时打开网页 | 可选草稿、派发、对话处理 |
| Cursor `cursor` | `cursor.zip`，注册到 `~/.cursor/mcp.json` | experimental | 本地 MCP 试验，卡片待验，可读文本或打开网页 | 仅查询与可选草稿，拒绝派发和对话处理 |

这些选项表示[配对服务](../../backend/src/task_center/plugin_pairing.py)允许申请的范围。派发依赖已授权且启用执行订阅的设备，对话处理还需单任务授权、网页确认与有效租约。安装插件不会开启后台执行。所有宿主的实际安装、组件渲染和交互操作均待实机核验。

## 工具发现与个人工作台回退

1. 在隔离环境用合成账号打开 DevFlow 的 `/automation`，核对来源、签名指纹和下载摘要。ZIP 包解压后可用 Node.js 18+ 执行 `node install.cjs`。保留宿主确认步骤。未配对的桥接仅列出 `connect_devflow`。核对浏览器中的设备码、客户端与项目，首次只选测试项目，关闭可选权限。
2. 配对后刷新 `tools/list`。普通配对授予 `tasks:read` 与 `workbench:read`，应发现 `get_workbench`，不应发现 `get_team_flow`。即使旧缓存仍显示团队工具，直接调用也应返回 `FORBIDDEN`。
3. 团队工具缺失或被拒时，客户端可显式调用 `get_workbench({"view":"execute","limit":20})`，从 `data.items` 核对本人任务。可改用 `created` 或 `review`。无卡片时读文本，缺少工作台权限时回到网页登录并打开「我的工作」。个人列表只代表本人范围，不可据此推断团队空闲。此回退由调用方选择，服务端不会自动转换请求。
4. 独立委托凭据同时具有 `tasks:manage` 和 `tasks:read` 时，才应发现 `get_team_flow`。传 `{"project_id":"p1"}` 或附加可选的 `task_id`，核对 `data.as_of`、`data.desks` 和 `data.handoffs`。项目、任务类型和成员权限仍生效。工具标注 `readOnlyHint=true`，拒绝额外的 `status` 字段。管理权限还可能开放其他写工具，勿为显示卡片扩大插件授权。
5. 在平台断开对应设备，刷新工具列表，应只见连接工具，旧授权无法读取任务。若保留插件可重新配对。卸载 Cursor 或 CodeBuddy IDE 时退出宿主，在已验签的解压目录运行 `node install.cjs --unregister`，核对其他服务仍在。该操作仅取消本机注册，仍需在平台撤权。

## 回归证据与实机待验项

在仓库根目录使用已安装的依赖。以下 pytest 临时目录专供本轮测试，运行时会重建。

```bash
root="$PWD/.agent-tmp/office-dev/01"
mkdir -p "$root"
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$root/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/pytest" -q backend/tests/test_office_plugin_contract.py
DEVFLOW_REAL_CODEBUDDY=0 DEVFLOW_PLUGIN_E2E=1 .venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/bridge" -q backend/tests/test_plugin_e2e.py -k "packaged_bridge or (one_command and not codex)"
```

- [契约测试](../../backend/tests/test_office_plugin_contract.py)使用临时 SQLite、真实配对接口和进程内 MCP SDK。五个客户端标识分别走 2025-11-25 和 2026-07-28 两版协议，另测仅管理权限和双权限，12 项通过。
- [打包桥接测试](../../backend/tests/test_plugin_e2e.py)需要 Node.js 和本机回环端口，验证 stdio 到 HTTP 的拒绝、配对、工作台、断开和重连。本轮在 macOS arm64、Node.js 22.23.2、Python 3.13.18 下五包双协议共 10 项通过。另有 Cursor、CodeBuddy IDE 及模拟 CodeBuddy CLI 的一键安装 3 项通过，排除真实 Codex 注册。
- 实机验收请按宿主版本与操作系统分别记录空配置、已有其他服务、重装、拒绝配对、撤销和卸载结果。检查签名或摘要异常时安装是否中止，配置是否保留。仅记录脱敏证据，不保存设备码、凭据和业务内容。由主控汇总到[交接记录](progress.md)。
