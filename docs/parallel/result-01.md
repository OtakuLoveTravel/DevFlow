# 会话 01 交付记录

2026-12-16，基线 `3a79318` 及共享工作区改动。合成账号、隔离 SQLite、临时签名密钥与用户目录。未安装到用户宿主，未提交、推送或部署。

## F01 接入中心

1. 五包与配对测试覆盖未配对仅见连接工具，拒绝授权、摘要异常、签名变更、保留已有服务、断开失权与重连。Cursor 为试验状态。CodeBuddy IDE 与 CLI 分列，见[客户端矩阵](client-matrix.md)。
2. 统一签名包版本为 2.0.2。Cursor 和 CodeBuddy IDE 支持 `node install.cjs --unregister`，校验受管来源和配置，幂等取消注册，保留其他项、备份及本地文件。平台撤权独立操作。见[插件说明](../agent-plugins.md)与[签名说明](../plugin-signing.md)。
3. 主控已挂载 `/feature-01` 与 `feature01.router`。接入中心可进入五个安装入口、刷新设备状态、确认断开、管理事件订阅。普通插件不获管理工具，个人工作台回退由客户端显式调用。Cursor 可选创建任务草稿，禁止派发及交互执行。旧 OAuth 同意范围不新增扩展工具。
4. 隔离安装、空目录与已有配置合并已测。未运行真实 Codex 注册、真实 CodeBuddy CLI、Claude 原生安装、真实 Cursor 与 IDE 卡片或跨操作系统验收。页面验证为类型检查和服务端渲染，未以此替代浏览器或宿主现场验收。

## F18 开放接口

1. [扩展注册](contract-01.md)加载 feature01～06，按凭证筛选工具、校验参数、写入幂等与重放授权。接入会话 05 的领取、写入守卫。覆盖旧协议、未知字段、重复确认、撤权、授权收缩和独立实例凭证隔离。
2. 迁移 0031 增加订阅及回执表。提供[接口说明与迁移指南](integration-api.md)、版本清单、按凭证绑定的拉取和逐条确认、[可执行适配器](../../scripts/devflow_events.py)。无外发回调，适配器先存本地再确认，断线重拉可去重。已验证 0030 → 0031 → 0030。
3. [容量用例](../../backend/tests/test_integration_capacity.py)在 macOS arm64、Python 3.13.18、单实例 SQLite 下创建一个合成任务及额外 500 条事件。一次采样的 30 轮单客户端拉取与确认中，每页 50 条，读取 P95 为 9.19 ms，确认 P95 为 5.97 ms。人为持锁 50 ms 时确认总耗时 62.66 ms。初始 503 条，确认 31 条后积压 472 条，数据库逻辑页增长 86,016 字节。SQLite 快照恢复、完整性、外键及计数核对共 3.01 ms。样本不含网络、附件、全量业务恢复与持续并发，未设生产容量目标。未切换数据库或共享租户架构。

## 复测

仓库根目录执行。使用专属临时目录，pytest 会重建对应的 basetemp。实际未运行全量测试或构建，由主控统一协调。

```bash
root="$PWD/.agent-tmp/office-dev/01"
mkdir -p "$root"
export PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$root/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/modules" -q backend/tests/test_{mcp,mcp_member_actions,mcp_ai_confirmation,mcp_own_task_scope,agent_oauth,plugin_workbench,office_plugin_contract,office_api,integration_contract,integration_capacity,handoff,feature04,today_plan}.py
.venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/install" -q backend/tests/test_{plugin_install,agent_plugins,plugin_pairing}.py -k 'not codex_real_registration'
DEVFLOW_REAL_CODEBUDDY=0 DEVFLOW_PLUGIN_E2E=1 .venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/bridge" -q backend/tests/test_plugin_e2e.py -k 'packaged_bridge or (one_command and not codex)'
.venv/bin/python -m pytest -p no:cacheprovider --basetemp="$root/capacity" -q -s backend/tests/test_integration_capacity.py
npm --prefix frontend test -- tests/feature01.test.ts tests/plugin-install.test.ts tests/automation.test.ts
(cd frontend && node_modules/.bin/vue-tsc --noEmit)
```

后端专项 155 项通过，安装与配对 45 项通过、排除 1 项，双协议桥接及隔离安装 13 项通过、排除 1 项。容量已计入 155 项。前端 11 项通过，类型检查无错误。主控 00 负责合并后全量回归和安排实际宿主及试点验收。
