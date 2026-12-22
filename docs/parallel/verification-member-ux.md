# 普通成员操作与平台插件验证

2026-12-22 · 本次在本机隔离环境验证。未对真实业务库执行迁移，未发布插件或部署服务。

## 已核对的内容

| 入口 | 检查项 |
| --- | --- |
| [任务中心和我的任务](../member-task-authoring.md) | 同项目的公开待认领任务、非参与成员、跨团队筛选、日期边界、送验及完成时间。任务表单、列表、报告、导出、订阅和插件停用工时。历史快照和原始记录保留。 |
| 已完成列表和详情 | 五种任务派测、指定或留空测试人、重复点击、不同验收轮次、取消后重派、失败回滚。 |
| [团队休假与日期](../calendar-and-leave.md) | 同队成员没有共享项目也能查看日期。备注按维护权限保护。本人和有维护权限的负责人可增改或撤销。假期只提示。上海和纽约分别检查 2027 年 1 月 31 日、春节、节气和纪念日。 |
| [虚拟办公室](../office-floor.md) | 两间办公室 6 人和 1 人、单人、同一房间、23 人、100 人。390 和 1920 像素宽度，浅色和深色主题。检查房间边界、工位和可读性。 |
| [插件与订阅](../agent-plugins.md) | 项目授权与本人账号授权分别测试。验证账号停用、项目或团队角色变化、换令牌、重复请求、身份冒用、过期确认、私密值、本人拒绝、审批和只读用户。 |
| [前端操作目录](../plugin-frontend-actions.md) | 20 个网页入口，220 个已登录业务接口，288 个命名操作。按代码对照已注册接口和动态动作，260 项可由工具按权限直接调用，28 项需本人参与。 |

目录覆盖检查用于发现遗漏的业务接口和新增的页面。它不表示每一项都在真实客户端上手工操作过。缩放、主题、本机安装等交互仍由所在的网页、设备或宿主处理。本人确认页不向插件开放。

## 验证结果

- 前端 109 个测试文件，798 项通过。Vue 类型检查通过。
- 后端 135 个文件分四批串行运行，分别通过 517、364、288、342 项，共 1,511 项。30 项并发或真实安装用例未选入。
- 任务执行器、订阅返工、恢复、Windows 订阅、工作技能及本机确认补测 123 项通过，排除文件锁并发与大文件传输两项。
- 新增账号工作台后，重跑插件与权限相关用例 200 项通过，10 项未选入。这里与前两项有重叠。
- 本机无头 Chrome 加载按需打包的前端和临时演示数据，页面请求转入测试应用。桌面和手机宽度下走查常用页面、日期筛选、登记及撤销假期、派测和插件确认。没有连接生产服务、真实邮件或外部任务。
- 五种客户端身份使用隔离的配对流程和 MCP SDK 验证。CodeBuddy 侧栏使用打包后的 VSIX 和模拟宿主验证。实际客户端安装、外部 OAuth、真实桌面壳、并发压力、完整生产构建和线上升级未验证。

## 复核关键用例

在仓库根目录使用已安装的前后端依赖。以下命令只跑关键路径，全部按顺序执行。

```sh
mkdir -p .agent-tmp/member-check
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DISABLE_SCHEDULER=1
export TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/member-check/data"
export PYTHONPATH=backend/src
.venv/bin/python -m pytest -q -p no:cacheprovider --basetemp=.agent-tmp/member-check/pytest \
  backend/tests/test_task_dates_only.py backend/tests/test_migrations.py \
  backend/tests/test_leave.py backend/tests/test_test_dispatch.py \
  backend/tests/test_platform_access.py backend/tests/test_platform_actions.py \
  backend/tests/test_platform_catalog.py backend/tests/test_platform_review.py \
  backend/tests/test_plugin_cross_host.py backend/tests/test_codebuddy_sidecar.py
GOMAXPROCS=1 npm --prefix frontend test -- --no-file-parallelism --maxWorkers=1
node --max-old-space-size=1408 frontend/node_modules/vue-tsc/bin/vue-tsc.js --noEmit -p frontend/tsconfig.json
```

## 升级影响

按[现有升级流程](../getting-started.md#升级和恢复)备份后，应用 [0040 请休假](../../backend/migrations/versions/0040_leave.py) 和 [0041 测试工单](../../backend/migrations/versions/0041_test_ticket.py)。迁移测试核对旧假期记录、原任务、模型差异和数据库完整性。已有任务令牌不会获得平台操作权限。使用本人账号范围需要用户单独授权。
