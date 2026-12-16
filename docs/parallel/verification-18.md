# F18 插件工作台和兼容性核验

2026-12-16，当前插件版本 2.1.4。对照[产品设计](../devflow-product-design.md)的 F01 接入中心、F18 开放平台及[会话 01 任务书](session-01.md)。本次专查 Claude Desktop、CodeBuddy 两类宿主和 Cursor，同时回归 Codex。仅使用本地签名包、隔离身份和模拟宿主。未安装、更新或连接真实客户端，未外发包。

## 交付范围

| 宿主 | 安装与使用 | 边界和回退 |
| --- | --- | --- |
| Claude Desktop | 通过打包的 .mcpb 连接。支持卡片的宿主可打开个人工作台 | 不提供卡片时在对话中按编号、标题、状态、截止和下一步回答，也可打开工作台网页 |
| CodeBuddy IDE | MCP 插件和可选工作台侧栏共用授权。本次侧栏按服务声明与本地允许列表的交集显示今日任务、收件提醒、交接状态、材料提取、开发活动、集成状态 | 老侧栏不显示无法调用的入口。连接失败提示刷新工具、检查读取权限及设备码配对。侧栏不能直接领取任务、创建后继会话或授权自动接力 |
| CodeBuddy Code CLI | 独立的插件市场包和文字引导 | 不假设具有 IDE 侧栏。没有卡片时通过工具查询并提供网页入口 |
| Cursor | 本地 MCP 实验包，保留已有配置 | 不支持会话执行或后台派单。读取及按授权创建草稿仍可用 |
| Codex 回归 | 保留单任务自动接力能力和原确认流程 | 仅符合服务端接力条件的凭证能发现自动接力工具及授权选项。普通只读连接也不会看到会话执行操作 |

- [服务端工作台](../../backend/src/task_center/entrypoints/mcp/server.py)发现结果按当前授权裁剪，不修改共享输入定义。工作台资源使用 `-r214`，同一权限模式仍接受无后缀、`-r211`、`-r212` 与 `-r213`。未更改旧版 v1 资源和业务权限判断。
- [工作台卡片](../../backend/src/task_center/entrypoints/mcp/workbench-v2.html)按宿主初始化返回的 `hostContext.locale` 选择语言。[CodeBuddy 侧栏](../../plugins/sidecar.cjs)使用宿主语言。未提供语言的卡片保留中文，配对桥按运行环境语言选择。翻译仅覆盖内置操作、状态与提示，用户任务、证据和项目名称按原文展示。仅能预览的宿主提供文字和网页回退。
- [配对桥](../../plugins/bridge.cjs)在未连接时只显示 `connect_devflow`。收到拒绝、过期或网络错误后按原因引导重试。无需把凭证复制到聊天中。升级会改变签名包的摘要，应按新清单验证和安装。

## 2.1.4 工作台增量复核

- 在集成状态分别显示可安装插件版本和最近上报版本，开放接口版本放到技术详情。连接信息缺失时不推断版本。按个人权限区分查询、建草稿、当前会话、定向派单、单任务接力和单独订阅。只读配对不会显示新建或直接执行操作。交互处理仍需本人确认，不改变服务授权。
- 管理连接返回同源 `/feature-01`。帮助和反馈入口仅接受预定的站内路径，跟随宿主语言。侧栏仅放行固定的相对路径组合，拒绝其他主机、未知参数和锚点。旧响应缺少链接时保留网站入口。模拟旧资源、缺少权限和双语场景均有回归。
- 工具发现与连接摘要取交集，侧栏再按本地允许列表过滤。内部心跳不列为对话操作。缺少关联工具时不提供派单、提交和附件选择。常用路径及权限边界见[开放接口说明](integration-api.md)。
- 以下合成数据回归覆盖 160 项后端及 Node 模拟，包括六种宿主与执行组合实际调用 `get_integration_capabilities`、卡片字段、受限链接、兼容别名和客户端声明。版本比较及前端签名等 3 项通过。模拟卡片浏览器脚本仅在本次专项执行语法检查，其实际运行由集成会话另行核对。未用 2.1.4 操作个人安装和实际授权。此前 [CodeBuddy 2.1.3 隔离安装记录](verification-codebuddy.md)仅对应当次包。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-03/ops" PYTHONPATH=backend/src   .venv/bin/python -m pytest -q --tb=short --basetemp="$PWD/.agent-tmp/design-review-03/pytest-ops"   backend/tests/test_{agent_plugins,plugin_pairing,codebuddy_sidecar,plugin_workbench,office_plugin_contract,interactive_workbench,devices,codex_relay,integration_contract,plugin_cross_host,mcp}.py
npm --prefix frontend test -- tests/plugin-install.test.ts
node --check plugins/bridge.cjs
node --check plugins/sidecar.cjs
node --check backend/tests/workbench_shortcuts.cjs
```

## 2.1.3 历史检查

从仓库根目录使用 Bash 或 Zsh 执行。临时数据均写入仓库的隔离目录。

```bash
mkdir -p .agent-tmp/quality-ui/f18
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/f18/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest -q --basetemp="$PWD/.agent-tmp/quality-ui/f18/final" backend/tests/test_{agent_plugins,plugin_install,plugin_pairing,codebuddy_sidecar,plugin_workbench,office_plugin_contract,interactive_workbench,devices,codex_relay,integration_contract,plugin_cross_host,mcp}.py -k 'not codex_real_registration_and_upgrade'
DEVFLOW_PLUGIN_E2E=1 .venv/bin/python -m pytest -q --basetemp="$PWD/.agent-tmp/quality-ui/f18/loop2" backend/tests/test_plugin_e2e.py -k 'not installer'
node --check backend/tests/workbench_shortcuts.cjs
```

- 专项 178 项通过，排除真实 Codex 注册升级 1 项。新增[跨宿主测试](../../backend/tests/test_plugin_cross_host.py)中 13 项覆盖 6 种授权组合、五包双语未配对发现、CodeBuddy 中英文侧栏授权交集与回退。
- 第二条 pytest 使用 127.0.0.1 临时端口、一次性密钥和模拟工作区，禁用浏览器拉起。五个包分别用 2025-11-25 和 2026-07-28 协议走完首次拒绝、重新批准、设备在线、读取、断开与重新配对，10 项通过。排除实际一键安装路径 4 项。该批执行期间继续完善了工具发现文案和卡片回退，后续专项覆盖最终代码。
- [卡片模拟宿主脚本](../../backend/tests/workbench_shortcuts.cjs)已加入英文入口、保留原文、预览状态和新版侧栏场景。语法检查通过，集成会话已按[浏览器验证说明](../plugin-e2e.md)配置依赖后运行 `node backend/tests/workbench_shortcuts.cjs`，退出码为 0。

## 仍需外部验证

- 实际宿主版本是否支持 MCP Apps、侧栏是否可安装、语言设置是否透传、卡片重载及宿主升级表现，需要按[兼容矩阵](client-matrix.md)逐端实测。插件交付件验证不能代替原生界面的验收。
- [开放接口](integration-api.md)的订阅、权限收缩和确认回执维持现有契约。生产部署仍需按[容量记录](result-01.md)评估持续积压、恢复时间及隔离，未以本地样本推断生产容量。
