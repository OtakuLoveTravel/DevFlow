# 插件订阅与授权联通测试

2026-12-16 · 隔离环境验证。测试范围包括五种发布包的本机桥接，以及 Codex、Cursor、CodeBuddy IDE 和 CodeBuddy Code CLI 的单命令安装。Claude Desktop 采用原生 MCPB 扩展，单独验证其包内服务。

## 如何复验

在仓库根目录执行。需安装 Python 3.12 以上版本、后端开发依赖、Node.js 18 以上版本，并允许测试进程临时监听本机回环地址。完整安装测试要求 Codex CLI 可用。默认使用 POSIX 脚本模拟 CodeBuddy CLI。用真实 CLI 验证时，确保 codebuddy 和 codex 命令均可用。

```bash
DEVFLOW_PLUGIN_E2E=1 .venv/bin/python -m pytest -q backend/tests/test_plugin_e2e.py
DEVFLOW_PLUGIN_E2E=1 DEVFLOW_REAL_CODEBUDDY=1 .venv/bin/python -m pytest -q backend/tests/test_plugin_e2e.py
DEVFLOW_PLUGIN_BROWSER=1 .venv/bin/python -m pytest -q backend/tests/test_plugin_browser.py
node backend/tests/workbench_pagination.cjs
node backend/tests/workbench_shortcuts.cjs
```

浏览器用例要求 Chrome 及 Node 可解析的 playwright-core，可通过 NODE_PATH 指定依赖目录。桌面和触屏用例在沙箱 iframe 中模拟宿主，接通实际服务与桥接，覆盖草稿、授权、领取、附件、审校、送验和验收后退回。

`workbench_pagination.cjs` 使用合成数据检查 73 条任务分页、窄屏布局、跨页勾选、切换筛选、失败重试和订阅设备选择。它只记录模拟的派发请求，不会启动实际订阅。

不设置 `DEVFLOW_PLUGIN_E2E=1` 时默认跳过，避免日常单元测试启动临时服务。可加 `-k 2025`、`-k 2026` 或 `-k installer` 分别验证两版 MCP 和安装器。不需要已有 DevFlow 服务、真实账号或外部模型。

## 核对内容

每个用例使用独立的 SQLite 演示库、合成任务与用户、临时签名密钥、随机回环端口和隔离的用户目录。自动打开浏览器已关闭。授权使用本人登录流程的测试账号、真实 Cookie 与 CSRF 校验。整个过程不启动任务调度或访问业务仓库。

| 范围 | 复验内容 | 边界 |
| --- | --- | --- |
| 五份插件包 | 核对清单摘要，通过 MCP Python SDK 启动下载包内的 Node 服务。分别使用 2025-11-25 和 2026-07-28，合计 10 项 | 使用真实 stdio、HTTP 和服务端 SDK。未调用客户端的模型服务 |
| 首次连接 | 未授权仅显示连接工具，资源和模板为空。核对用户码，拒绝首次请求，确认无凭证落地，再发起新请求并授权 | 只为本机合成用户授权 |
| 授权后 | 核对工具和资源变更通知、工作台卡片、实际任务编号、设备首次心跳、未开放自动领取和验收权限 | 不代表真实宿主能渲染全部卡片 |
| 断开和重连 | 断开设备后只剩连接入口，再次授权并核对新的设备编号和工作台数据 | 旧设备不能继续执行 |
| 四种单命令安装 | 从清单读取命令，校验错误摘要不能执行，正确摘要可注册、完成授权并写入独立配置，合计 4 项 | Codex 使用真实 CLI，Cursor 和 CodeBuddy IDE 实际写入临时 MCP 配置，CodeBuddy CLI 可切换至真实客户端验证安装、列出插件及同版本重装 |

Codex 包的两套协议测试还会启用交互权限，在隔离环境登录并确认「在此对话处理」，通过仅面向工作台的 `upload_output` 上传合成附件，重复每个分块，核对最终只保存了一份内容一致的文件。其余四个包验证默认不公开上传工具。宿主负责遵循 `visibility: ["app"]`，桥接和服务仍分别校验权限及当前租约。

Cursor 可用 `-k cursor` 单独复验。覆盖两版协议读取任务、允许创建草稿、拒绝配对、设备断开后禁止读取和重新配对，以及命令安装和重装。实际 Cursor 宿主与卡片渲染待验。

测试不覆盖真实组织策略、客户材料、真实账号下的插件审批及日常使用体验。手动验收参见[插件说明](agent-plugins.md)、[签名核对](plugin-signing.md)和[CodeBuddy 侧栏](codebuddy-sidebar.md)。
