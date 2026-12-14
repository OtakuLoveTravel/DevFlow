# 小团队协作升级本地验收记录

2026-12-14 在独立演示库和自动化测试库验证。依据[需求及 12 项验收口径](small-team-workflow.md)和[实施计划](superpowers/plans/2026-12-14-small-team-workflow.md)。本记录不代表已部署到业务环境。

## 从一张任务开始

1. 在「团队与项目」授权项目、设置主责团队和成员。工作总览按实际职责提供执行、提出或负责、验收、项目、团队和组织视角。项目风险可查看明细，团队负荷显示个人本周计划、实际投入和周容量。
2. 在「任务中心」选需求、工单、缺陷、开发任务或文件任务。填写工作说明、完成要求和必要材料，确认执行人、验收人及通知对象后发布。小事直接交付，需要独立验收时再建关联单。
3. 认领或开始后可回报进展、登记受阻、补材料、送验。验收人核对本版证据，退回时写明原因。补交保留前版和差异。验收通过计入完成。
4. 在「报告中心」预览事实、保存快照，按需订阅个人和团队的日报、周报及月报。在「智能订阅」检查本人的执行条件、领取与回报，最终验收仍由人完成。

## 暂停任务的复查样例

在「任务中心」选择「已暂停」。对本人有管理权限的任务，电脑和手机都直接显示「继续任务」「终止任务」。选「继续任务」先看到原计划和建议日期，确认后才生效。

| 现场操作 | 实际结果 |
| --- | --- |
| 12 月 14 日查看原计划 12 月 8 日至 11 日的暂停需求 | 保留原截止日，日期未标红，筛选后逾期未完成为 0 |
| 打开继续窗口 | 建议新计划 12 月 14 日至 17 日，提示回到进行中。取消后仍暂停，原计划未变 |
| 将另一张进行中工单暂停，在手机上改结束日期并确认 | 回到进行中，详情可见两版计划，后续完成了送验、退回、补交和验收 |
| 从已完成工单关联缺陷，发布、暂停并尝试终止 | 空白原因被拦截。填写原因后「已终止」可查，原工单仍已完成，双向关联可追溯 |

按北京时间和原计划自然日跨度重排。无完整原排期时，优先保留未来截止日，否则默认当天结束。历史导入任务缺少原阶段时回到待开始。重排只更新计划起止日期。实际开工、工时、交付及历史快照保留。终止沿用 `cancelled`，可以维护负责人，不能恢复执行。详见[状态与操作](task-closure-quick-actions.md)。

## 验证范围

在隔离的待发布源码上，后端 923 项、前端 39 个文件共 297 项通过。Vue 类型检查与生产构建通过。Vite 提示主脚本在 gzip 前约 1.48 MB，超过默认分块提醒阈值。

用 Chrome 的两个演示账号跑通工单派发、开始、工时、送验、退回、补交及验收。在 320 至 1440 像素的 14 种宽度核对报告标签横排。1440 像素宽的桌面工具栏高 94 像素。1303 与 390 像素宽的账号页，两行绑定按钮与输入框分别对齐。详见[界面截图](screenshots.md)。

分别从页面下载个人和团队的周报、月报，核对 Word 和 Excel 指向同一快照。个人和团队的周报明细均能导出历史版本。在手机宽度实际打开历史快照并返回最新。

| 验收项 | 已核对的行为 | 主要证据 |
| --- | --- | --- |
| 1 团队与项目 | 管理权限、成员撤权、项目授权及跨团队工作 | `test_project_workflow_core.py`、`organization-workbench.test.ts`，演示管理员与研发成员切换 |
| 2 类型和关联 | 五类任务共用流程，工单独立建单、双向关联、筛选、导出和权限隔离 | `test_ticket_workflow.py`、`ticket-workflow.test.ts`，浏览器从工单关联缺陷 |
| 3 材料 | 粘贴、20 份与第 21 份、20 MiB 和超限、部分失败补传、私有材料 | `draft-attachments.test.ts`、`workflow-interactions.test.ts`、`test_ticket_workflow.py` |
| 4 生命周期 | 认领竞争、改派、延期、暂停、重排、终止、冲突及历史导入兼容 | `test_resume_schedule.py`、`test_project_workflow_core.py`、`task-quick-actions.test.ts` |
| 5 交付与验收 | 必交文件、旧版拦截、退回后再送验、查看版本差异 | `test_ticket_workflow.py`、`test_workbench.py`，浏览器逐版验收 |
| 6 角色与分析 | 角色重叠去重、项目下钻、个人和团队范围、组织告警、成员投入 | `workbench.test.ts`、`organization-workbench.test.ts`、`test_workbench.py` |
| 7 报告与订阅 | 个人与团队日周月报、短月月末、固定版本、停用与恢复、旧快照、同日去重、重复订阅接替和撤权 | `test_stage_reports.py`、`test_self_report_subscriptions.py`、`test_daily_reports.py`、`daily-reports.test.ts` |
| 8 任务邮件 | 发布、改派、退回、送验、地址未验证、结果不确定、失效提醒不发 | `test_task_dispatch.py`，使用模拟 SMTP |
| 9 AI 辅助 | 授权范围、模型调用失败、人工确认和可核对的报告事实 | `test_dashboard_analysis.py`、`test_assistant_staging.py`、`test_assistant_draft_intent.py`，模拟模型 |
| 10 自动执行 | 同一凭证权限、私有材料、远程人工、领取、回填、送验、重放、旧租约 | `test_task_dispatch.py`、`test_workspace_leases.py`、`test_mcp.py`、`test_agent_runner.py`，使用隔离客户端和服务 |
| 11 交互 | 1280×720 和 390×844 的工作台、任务、报告与订阅，页面返回、过期请求及错误处理 | 浏览器走查、`compact-layout.test.ts`、`workflow-interactions.test.ts`、`organization-workbench.test.ts` |
| 12 兼容和性能 | 空库、历史库、备份恢复、原任务链接、旧周报与大列表 | `test_migrations.py`、`test_daily_reports.py`、`test_backup_import_sources.py`、`test_ticket_workflow.py`、`test_workbench.py` |

独立复核后修复了隐藏筛选、账号残留、历史范围与收件人隔离、排队漏投、过期通知、缺材料权限误判以及旧租约重新生效的问题。任务列表和个人日报在 1 张与 50 张各有两份共享材料的测试中分别保持 23、36 次数据库查询。团队负荷单独读取成员投入，1 张和 20 张有效任务的查询次数一致。上述数字来自合成样例。

## 本地复查命令

在仓库根目录、已安装项目依赖的环境下执行。数据目录指向独立测试路径，不使用真实业务库。

```bash
env -i HOME="$HOME" PATH="$PATH" LANG=en_US.UTF-8 PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/team-flow-check" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests -q --tb=short
npm --prefix frontend test
npm --prefix frontend run build
git diff --check
```

## 迁移、恢复和联调边界

- 启动前按[数据与恢复](../README.md#数据与恢复)备份数据库和附件。迁移 `0019` 区分日报与周报，存量订阅按周报保留。迁移 `0020` 增加任务关联，`0021` 增加自助订阅与月报发送日期。暂停恢复沿用任务状态、活动和计划版本表。
- 已将独立演示库备份恢复至新目录。完整性检查通过，11 张任务、1 条关联、25 条活动、12 个计划版本、4 个交付和 1 份报告快照的数量一致。已有日报或关联记录时，回退应恢复升级前备份，避免旧服务误发或丢失关联。
- [报告与邮件](weekly-mail-and-manual-refresh.md)由配置的服务端订阅调度。首次固定的同范围日报快照会被同日订阅复用。任务邮件须有已验证邮箱及有效发件路由。[个人智能订阅](agent-subscription.md)须在对应成员的客户端启用，平台页面仅展示可核实的条件和回报。
- 本地验收使用模拟发送、模拟模型及隔离客户端。真实送达、模型质量和实际仓库执行仍需在获授权的目标环境验证。
