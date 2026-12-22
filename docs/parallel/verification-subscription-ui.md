# 插件与任务订阅页面核对

## 2026-12-22 使用流程

原来的页面把安装插件、授权单项任务、设置后台领取和接续会话放在一起。用户只想查任务时也会看到凭证、仓库和调度说明。只读配对还可能被列成后台凭证，导致用户以为再加权限就能自动领取。

| 用户要做的事 | 现在从哪里开始 | 验证要点 |
| --- | --- | --- |
| 在对话里查任务 | 「插件与设备」选择客户端，配对后说「打开我的任务」 | 默认只读。全选当前项目只影响本次选择，委托 Codex 处理未来项目另有明确选项。修改范围后要重新核对设备码。 |
| 让本机按时领取 | 「任务订阅 → 我执行 → 订阅设置」 | 先核对任务、工作目录和个人凭证。复制指令不会启动任务。客户端执行首次配置才会注册并扫描，更新沿用原启停状态。 |
| 接续一项任务 | 在 Codex 项目会话提供任务号，在「Codex 自动接力」核对并确认 | 单独核对任务、设备、有效期和次数。插件配对、后台订阅都不代替这项确认。 |
| 排查未执行原因 | 在「我执行」看任务状态，展开「还有 N 项」 | 暂停和受阻优先展示原因。已有凭证缺少操作权限时打开凭证管理。对话插件和 OAuth 凭证不算作后台凭证。 |

任务列表只保留一套阶段筛选。查看「我创建」「我验收」只请求相应的工作台数据。插件卡片复用 `get_workbench`，收起「更多工具」时清除查询内容。卡片不可用时可用文字查询，或在网页查看本人任务。权限、租约、版本和幂等校验仍由服务端执行。

### 实测范围

- 前端 105 个测试文件、733 项通过，Vue 类型检查通过。后端 17 个相关测试文件、218 项通过，排除 11 项并发或真实 Codex 注册测试。
- 在临时演示库中通过 FastAPI TestClient 和无头 Chrome 核对中英文页面、窄屏、只读配对及凭证领取。用合成设备和模拟响应核对指定设备、取消操作、设备读取失败和复制失败。个人凭证表单使用模拟签发响应。未访问真实成员数据。
- 插件源码版本 2.1.11。检查了 Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI 和 Cursor 五种包的生成和签名。模拟宿主验证卡片的权限、筛选、工具展开与收起。Cursor 仍为试验接入。后台指令覆盖 Codex、Claude Code 和 CodeBuddy Code CLI。
- 页面使用相关模块的临时 Vite 构建。未构建发行版，未在真实宿主安装插件、注册本机服务或执行真实任务。跨设备交接、客户端启停和第三方费用仍需独立验收。参见[插件指南](../agent-plugins.md)和[个人任务订阅](../agent-subscription.md)。

### 复验命令

按[本地开发说明](../getting-started.md)准备依赖后，从仓库根目录依次运行。以下命令覆盖单元和接口测试。模拟宿主另需本机有 Chrome 且 Node 能解析 `playwright-core`。

```sh
GOMAXPROCS=1 npm --prefix frontend test -- --no-file-parallelism --maxWorkers=1
node --max-old-space-size=1408 frontend/node_modules/vue-tsc/bin/vue-tsc.js --noEmit -p frontend/tsconfig.json

mkdir -p .agent-tmp
check_dir=$(mktemp -d "$PWD/.agent-tmp/subscription-check.XXXXXX")
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DATA_DIR="$check_dir/data" \
  PYTHONPATH=backend/src .venv/bin/python -m pytest -p no:cacheprovider -q --basetemp="$check_dir/pytest" \
  backend/tests/test_task_dispatch.py backend/tests/test_plugin_workbench.py backend/tests/test_agent_subscription.py \
  backend/tests/test_subscription_setup.py backend/tests/test_subscription_startup.py backend/tests/test_agent_plugins.py \
  backend/tests/test_plugin_pairing.py backend/tests/test_plugin_confirmation_receipt.py backend/tests/test_plugin_batch_preview.py \
  backend/tests/test_plugin_cross_host.py backend/tests/test_plugin_renewal.py backend/tests/test_plugin_workspace_sections.py \
  backend/tests/test_interactive_workbench.py backend/tests/test_office_plugin_contract.py backend/tests/test_devices.py \
  backend/tests/test_plugin_install.py backend/tests/test_workbench.py \
  -k "not (device_single_use_and_scopes or key_is_private_and_concurrent_first_loads_agree or confirm_only_by_browser_owner_and_once or directed_claim_is_exclusive_versioned_and_idempotent or confirm_claim_once_and_submit or interactive_relay_requires_matching_snapshot_and_one_confirmation or codex_real_registration_and_upgrade)"

node backend/tests/workbench_shortcuts.cjs
```

## 2026-12-16 旧版页面记录

2026-12-16，依据[产品设计](../devflow-product-design.md)的任务状态、执行与验收约束，核对网站的“我执行”“我创建”“我验收”。本次只验证页面逻辑、权限入口与中英文渲染，使用合成任务。没有注册设备、运行第三方客户端、真实送验或写入业务记录。

### 哪些证据能支持页面结论

| 场景 | 展示和操作 |
| --- | --- |
| 执行器预览 | 只计入对应客户端未吊销的后台执行设备。对话插件单独管理。在线、暂停、未启用、自动领取与仅接收指定任务分开看。生成启用指引处提醒第三方额度和费用未上报的含义。 |
| 指定设备 | 按任务关联本人的指定请求。等待设备不等于已经领取。超时、预检失败或任务版本变化后可重新指定或取消，保留原有确认步骤。 |
| 领取与进展 | 以服务端阶段与领取有效期为准。确认 AI 授权后仍等领取。领取后等首次进展。依据最近一次时间记录标识过期，用户刷新后读取最新结果。 |
| 单次接力 | 单独标记同一任务、同一版本、仍有效的 Codex 接力，显示具体阶段与到期时间。旧接力回执不能证明任务已验收。 |
| 送验与验收 | 送验仍待人工核对。验收结论取自当前任务状态，验收人与时间只取本版最后一条通过记录。最新摘要可展开阅读，退回后原文保留，按钮取自允许动作。 |
| 边界 | 只读角色不能借预览链接访问安装、设备与凭证管理。现有服务层继续校验身份、权限、任务版本及领取资格。 |

### 验证方法

从仓库根目录进入前端运行专项测试。

```sh
cd frontend
npm test -- tests/automation*.test.ts tests/workflow-interactions.test.ts tests/column-scroll.test.ts tests/i18n.test.ts tests/no-auto-refresh.test.ts
```

9 组 124 项通过。独立 Vue 类型检查覆盖 AutomationPanel 及依赖，未构建发行包。模拟时间测试确认最近一次记录到期时只更新页面标记、没有额外网络请求，卸载后定时器清零。中英文组件渲染测试覆盖长摘要、历史退回、验收与只读模式。

页面展示的是最近一次读取结果。设备、任务和接力通过不同接口读取，刷新时可能正好发生变更。真实多设备并发、客户端登录、第三方计费与跨设备交接应由独立环境验收，以上测试不证明这些外部结果。
