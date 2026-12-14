# 小团队协作升级实施计划

> 执行者按 superpowers:subagent-driven-development 分工，每项先验证原有缺口，再逐项复测。复核及命令见[本地验收记录](../../small-team-acceptance.md)。

**目标**　从团队授权、收单到交付、汇报及授权自动处理，在现有页面形成可追溯的小团队协作流程。

**架构**　复用任务服务、权限、状态机、报告事实、通知队列及本人执行器。基于现有 Vue 工作区组织角色清单，复用任务详情和单一动作入口。

**技术栈**　Vue 3、TypeScript、Pinia、Element Plus、FastAPI、SQLAlchemy、SQLite、Alembic。

**需求依据**　[已确认的范围与 12 项验收](../../small-team-workflow.md)。

## 全局约定

- 直接在现有工作区开发，保留其他任务的改动。本次不自行提交、推送或部署。
- 以下前端路径相对 `frontend/src`，后端路径相对 `backend/src/task_center`。测试分别放到 `frontend/tests` 和 `backend/tests`。在仓库根执行 `npm --prefix frontend test -- 文件名` 或 `PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/文件名 -q`。
- 逐项先新增失败用例并运行确认缺口，再修改实现并复跑同一命令。敏感写入遵循权限、版本、租约及幂等校验。只用隔离演示数据与受控外部服务。

## 重点复核

- 同一人兼任多职时不重复汇总，切换账号和项目不沿用旧数据。
- 关联不泄露私有材料，不能跨未授权项目读写。
- 送验和验收不能混为完成，退回旧交付须保留。
- 日报和周报撞期、暂停恢复及重试不能重复发信。
- 任务可授权、本机已配置、客户端真实接手须分开表达。

## 任务卡

### A. 工作台与团队项目分析

验收 1、6、9、11。无依赖。改动 `App.vue`、`styles.css`、`components/Dashboard.vue`、`components/OrganizationPanel.vue`，新增 `workbench.ts` 与视角组件。

- [x] 用 `workbench.test.ts` 验证重复角色只计一次、无权项目不出现、逾期优先、无数据有空态。
- [x] 将授权任务、项目、团队和当前成员传入 `workbench.ts`，输出各角色的重点指标、风险和明细。增加团队投入、项目风险下钻与 AI 摘要入口，导航分组。
- [x] 复测该文件及 `dashboard-analysis.test.ts`、`task-closure.test.ts`，在主管和成员账号检查首屏及切换。

### B. 工单、建单与关联

验收 1、2、3、9。无依赖。改动 `services.py`、`api.py`、任务类型校验、`domain.ts`、`components/TaskForm.vue` 和 `components/TaskDetail.vue`。

- [x] 用 `test_ticket_workflow.py` 和 `ticket-workflow.test.ts` 验证 `ticket` 类型、专属字段、关联来源可见性及跨权限拒绝。
- [x] 扩展类型、模板、助手及报表链路。建单按类型引导材料，支持选择主责团队、验收人和必交文件。从原任务创建关联草稿，详情双向查看获准的关联单。
- [x] 复测上述文件及 `draft-attachments.test.ts`，核对五类任务和历史数据不受影响。

### C. 执行、材料与逐版验收

验收 2、3、4、5、11。依赖 B 的详情入口。改动 `components/TaskDetail.vue` 和任务阶段、材料组件。

- [x] 用 `ticket-workflow.test.ts` 覆盖退回、受阻、待验收和只读状态的下一步动作。
- [x] 根据当前状态、允许操作和最新交付，展示责任人、完成要求、输入、过程、交付和验收证据。把执行环境信息折叠，发布前核对对象。
- [x] 复测操作、必交与旧版冲突，演示工单送验、退回、补交和验收。

### D. 日报、周报与定时订阅

验收 6、7、8、9、12。无依赖。改动 `report_subscriptions.py`、`extended.py`、`integrations/records.py`、邮件发送前报告授权、`components/ReportsPanel.vue`，增加日报组件和必要迁移。

- [x] 用 `test_daily_reports.py` 及 `daily-reports.test.ts` 覆盖个人、团队、跨日、缺配置、撤权、日周同日去重与暂停。
- [x] 实现按北京时间选日、今日事实与次日计划、不可变历史和自动投递。报告中心提供日周切换、订阅和投递状态，历史周报和旧订阅保持原有语义。
- [x] 复跑日报与已有个人、团队报告及邮件测试，验证空库和历史库升级。

### E. 任务邮件与智能订阅

验收 4、5、8、10。无依赖。改动 `integrations/mail.py` 任务通知、`services.py` 通知触发、订阅查询及独立的 `components/AutomationPanel.vue`、`components/TaskDispatch.vue`。

- [x] 用 `test_task_dispatch.py` 和 `automation.test.ts` 覆盖派发对象、送验、重复通知、未验证地址、凭证和项目范围、远程任务与撤权。
- [x] 实现中文派发邮件与可追踪结果，提供任务详情的投递状态、个人执行条件检查、接入指引、订阅范围及回报明细。复用真人授权和现有客户端领取、验证与送验。
- [x] 复测任务邮件与订阅，确认未启用、无回报或缺配置时不误报执行成功。

### F. 任务中心与窄屏操作

验收 2、4、6、11。与 A 共用风险排序。改动 `components/TasksPanel.vue`、任务列表样式和路由入口。

- [x] 用 `workbench.test.ts` 与任务筛选测试核对受阻排序、页码保留和筛选前后范围。
- [x] 常用搜索和风险分组置前，折叠更多筛选，桌面优先显示负责人及期限，窄屏每行独立显示标题和动作。接通工作台、任务、报告与自动化页面。
- [x] 在 1280×720、390×844 分别打开、处理和返回任务，验证遮挡已消除，筛选仍生效。

### 补充范围

- [x] 已暂停行和任务详情提供继续与终止。暂停不计逾期，恢复时按北京时间重新确定起止日期，保留原阶段与交付记录。终止前确认原因，终止后不可恢复。
- [x] 覆盖历史导入、状态和权限、日期边界、版本冲突、旧租约和过期邮件。见 `test_resume_schedule.py`、`test_task_dispatch.py` 和 `workflow-interactions.test.ts`。

### G. 集成回归和交付

验收 1 至 12。依赖 A 至 F。更新 `README.md`、[需求文档](../../small-team-workflow.md)和测试记录。

- [x] 运行前后端测试、类型检查、构建及迁移测试。用隔离演示数据复核桌面、窄屏及角色切换。
- [x] 独立评审权限、历史兼容、投递和自动化边界，复测发现的问题。记录可信证据及外部联调限制。
- [x] 检查 Git 状态、空白、文档链接和交付范围。

## 验收项到任务的映射

| 验收项 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 对应任务 | A、B | B、C、F | B、C | C、E、F | C、E | A、D、F | D | D、E | A、B、D | E | A、C、F | D、G |

G 对全表进行集成核对。
