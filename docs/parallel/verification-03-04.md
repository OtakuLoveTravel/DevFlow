# 待办、排期、工作记录和报告验收

对照[设计稿](../devflow-product-design.md)、[03 任务书](session-03.md)和[04 任务书](session-04.md)。页面名称以本轮「消息与待办」「工作记录与周报」为准。复核和更改限 03、04 及关联的 F19 增量记录。

## 用户验收路径

| 设计项 | 操作与结果 | 代码和测试 |
| --- | --- | --- |
| F05 | 同任务只显示一行，标题下合并提醒原因。默认保留查看任务或交付及「更多」。展开逐条处理，不批量读取或授权。网页以任务组为单位分页，分别统计任务、消息和未读，非任务消息单列。已读保留待办，稍后延至一小时后，业务处理或失去权限后移除。按类型查看和关注配置在列表下方。分派、退回、授权、验收、到期、久未更新、受阻、执行失败和关注消息按任务与类别计算。同任务邮件和企业消息投递结果未知时只列一次，显示全部来源。新增一笔异常会恢复未读，旧编号不再直接打开 | [收件箱服务](../../backend/src/task_center/inbox.py)、[消息界面](../../frontend/src/components/InboxPanel.vue)、[跨渠道合并、过期与业务处理回归](../../backend/tests/test_inbox.py) |
| F09 | 提醒规则可按优先级、本人执行或协作过滤，截止提醒可提前 0 至 30 天，包含已逾期任务。试算和实际运行共用筛选。旧规则保持原条件。规则可停用，会员免打扰按北京时间执行，企业消息仅发数量摘要，未知投递人工核对。周期草稿不发布、不默认授权。排期与动态可选日期、看板或截止日历，拖动和批量平移先预览，填原因并确认。甘特图独立标签查看 | [规则服务](../../backend/src/task_center/workflow_rules.py)、[排期与接口](../../backend/src/task_center/feature03.py)、[规则试算、超时、权限、冲突及回滚](../../backend/tests/test_workflow_rules.py) |
| F06 | 工作记录保留人工录入、仓库绑定、待确认归属和纠错。原始编号与证据链接折叠。本轮补充 GitHub 风格的已结束检查和合并请求内评论，来源不匹配拒绝，未匹配唯一可见任务号时留待确认。相同来源重放只写一条，不推进任务状态 | [活动入口](../../backend/src/task_center/feature04.py)、[解析测试](../../backend/tests/test_activity.py)、[回调、纠错、四端共用分发器与投递验证](../../backend/tests/test_feature04.py) |
| F07 | 默认打开写周报。按本期验收、需要帮助、下一步待办、其他当前进度归类，每个任务只列一次。任务标题进入原单，结果区分送验与验收，显示进度、截止日期、阻塞原因及已有的提交和自动检查结果。原始记录、团队报告、历史与下载折叠。保存不发送。日周月按北京时间显示首尾两天，下载含中文证据类型、时间、版本和工时。Excel 单独保留逐条证据表，PPT 摘要分页。历史读取和下载复核可见范围及证据修订 | [报告事实](../../backend/src/task_center/integrations/evidence.py)、[下载](../../backend/src/task_center/integrations/brief_export.py)、[周报正文](../../frontend/src/components/WorkBrief04.vue)、[双语和折叠测试](../../frontend/tests/feature04.test.ts) |
| F14 | 查看指定日期到期与实际验收、临期、逾期、阻塞、验收积压、超载及连续失败。预计解除阻塞日晚于尚未过去的截止日时提示预计延期，不猜测无依据的完成日。只有已记录的未阻塞到阻塞变化能确定起点，缺失则保留未知。时长优先使用已知状态变化，避免与手工活动重复。周负荷以本周到期未送验的任务估时和主执行人周容量计。欠缺估时、容量或权限不完整时占比未知。每项可回看来源，管理者可以按任务版本标误报、停用规则。未按个人排名 | [风险与指标](../../backend/src/task_center/integrations/project_risks.py)、[指标、跨日、部分可见与暂停回归](../../backend/tests/test_project_risks.py) |
| F19 增量 | 项目事件游标、撤权、纠错重放与活动引用继续回归。客户端根据最新可见任务集合清理旧记录 | [增量测试](../../backend/tests/test_flow_events.py) |

## 插件核对

- Codex、Claude Desktop、CodeBuddy、Cursor 共用授权工具。具体可发现的工具取决于部署版本、宿主和凭证范围，详见[矩阵](client-matrix.md)。工作台只读连接不会自动获得项目管理或执行写权限。
- `get_notifications` 返回当前筛选下去重任务数、未读数、分类及来源。传 `notification_id` 再核对版本，实际确认沿用受控任务入口。消息已读、稍后和规则管理留在网页。
- `get_schedule_conflicts` 返回冲突对数、涉及人数和任务数，以及每对任务、执行人、重叠日期。网页链接携带项目与起止日期，网页按登录身份重查；若成员比插件权限更广，结果可能较多。
- `record_activity` 和 `link_git_commit` 复核租约、版本、范围、来源及请求号。`get_daily_report`、`get_weekly_report`、`get_monthly_report` 只读，任务项附相对地址。`get_project_risks` 返回最相关三项、总数与展开参数，展开后含周负荷和样本。报告与风险都不触发自动发送、改派或验收。

## 复验结果与边界

首次执行新用例复现跨来源重复、缺失检查事件、报告无链接、缺少预计延期和人员负荷、缺失提醒条件、缺失冲突汇总、未利用已记录阻塞变化。修复后，以下 129 项后端、21 项前端测试及 03、04 严格类型检查通过。

```bash
mkdir -p .agent-tmp/design-review-03
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-03/db" PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests/test_{inbox,acceptance_inbox,workflow_rules,flow_events,activity,feature04,project_risks,daily_reports,personal_reports,report_history_visibility}.py --tb=short
cd frontend
npm test -- tests/feature0{3,4}.test.ts tests/timeline-project.test.ts tests/feature-guides.test.ts
node_modules/.bin/vue-tsc --noEmit --strict --skipLibCheck --target ES2022 --module ESNext --moduleResolution Bundler --resolveJsonModule --types vite/client,node src/components/Feature0{3,4}.vue tests/feature0{3,4}.test.ts
```

采用隔离数据库、合成仓库事件和模拟渠道。未连接生产仓库、企业机器人、邮件系统或外部模型。真实四端点击与授权差异、外部服务回调、实际消息送达及 Office 排版需要另行实机核验。未运行 GUI 或全量构建。


## 消息列表二次复核

实机反馈指出 8 条消息对应 4 个任务，默认操作过多。更新[网页契约](contract-03.md)与[前端测试](../../frontend/tests/feature03.test.ts)后，新增归组、展开、逐条操作、同名任务、非任务隔离及分页回归。后端 28 项、前端 9 项和本模块类型检查通过。下列范围包含之前已有的回归，不累加计数。未在真实账号执行已读、授权或外发。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-03/ops" PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests/test_{inbox,acceptance_inbox,workflow_rules,flow_events}.py --tb=short
npm --prefix frontend test -- tests/feature03.test.ts
```

## F06 手填记录和 F07 跨期报告复核

- 手填文档、测试等记录只需真实凭证，内部以任务、类型、标准时间、凭证和结果在项目及本人范围内去重。Git 保留完整哈希，仓库、Webhook 和 MCP 仍需来源编号。纠错前的请求重放不得覆盖已更正归属。
- 日周月报按当前授权范围和北京时间报告期末取交集，与风险简报共用[任务历史还原](../../backend/src/task_center/integrations/task_history.py)。跨期改派、改期、阻塞和验收不再把后来的状态带回上一期。任务事件开始记录当时的进度百分比。旧记录缺少可验证的进度时说明未记录，无法判断状态的任务单列待核对。旧快照不改写。
- [后端回归](../../backend/tests/test_brief_cutoff.py)用北京时间 1 月 31 日周日送验、2 月 1 日零点通过的合成数据，核对个人与团队预览、Word、Excel、PPT 和晨会文本。核对文件内容，不涉及客户端打开、排版或外发。[前端回归](../../frontend/tests/brief-cutoff.test.ts)检查中英界面和请求参数。

以下命令后端 30 项、前端 13 项及源码类型检查通过，含已有回归。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/f07/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q --tb=short backend/tests/test_{feature04,work_brief_exports,project_risks,brief_cutoff,quick_capture_story}.py
cd frontend
npm test -- tests/{feature04,quick-draft-story,brief-cutoff}.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F09 规则预览与 F14 历史风险复核（2026-12-16）

- 规则预览显示配置时区、当地日期与 UTC 偏移，最近运行记录单独标记北京时间。切换触发方式或动作只提交可见条件，草稿仅允许所选项目的主责团队；切换项目重置团队，修改配置即失效旧预览。测试覆盖跨日和纽约夏令时切换后的偏移。
- 历史风险按北京时间次日零点之前的可见变更重建，共用 [任务历史投影](../../backend/src/task_center/integrations/task_history.py)。回放时恢复已记录的排期、负责人和验收结论，区分当时待验收、此后已验收或退回的任务。无历史原因时只标识当时阻塞，状态缺失的旧任务保留可核对的排期、列明编号，排除逾期和人员负荷推断。历史页不提供修改当前规则或标记误报的操作。
- 仅回看当前有权且未取消、未回收的任务。项目启停、成员容量、任务标题及估时、规则和误报设置仍取当前数据，历史页面不等同于当日完整数据备份。手工验收可将日期切到一项任务验收前一天，再核对验收当天和其后返工当天的待验收、逾期和完成数。
- 独立用例见 [管理流程服务回归](../../backend/tests/test_manager_workflow.py) 和 [管理流程组件回归](../../frontend/tests/manager-workflow.test.ts)。命令和关联模块测试结果见 [工位与执行验收记录](verification-05-19.md)。未向企业渠道投递真实通知。

## F05 待验收消息直达版本

[收件箱](../../backend/src/task_center/inbox.py)在任务权限、验收资格及流程条件检查后，批量查找当前最高交付版本。网页和 MCP 返回的消息链接共用交付标识。[网页](../../frontend/src/components/InboxPanel.vue)显示「查看交付 v2」并在点击时重新校验消息。重新送验、已验收或撤权使旧消息失效，网页刷新列表且不跳转。仅有旧台账归档或无实际交付时保留「查看任务」。打开不代替已读或验收。

隔离测试通过后端 30 项、前端 9 项及源码类型检查。用合成数据和内存路由核对目标链接与过期处理，未操作真实账号或浏览器。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/f05/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q --tb=short backend/tests/test_{inbox,acceptance_inbox,workflow_rules,flow_events}.py
cd frontend
npm test -- tests/feature03.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F14 项目分析复核（2026-12-16）

对照[产品设计第 7 节](../devflow-product-design.md)，[指标服务](../../backend/src/task_center/integrations/project_risks.py)与[交付指标](../../frontend/src/components/ProjectMetrics04.vue)已按同一口径展示。沿用当前任务权限和历史截止规则。统计区间为最早可见任务的北京时间创建日至所选日末，最晚不超过实际查询时刻。暂停、历史状态缺失的任务不进入指标分母。零分母显示“暂无样本”，有效零值保留。展开可查看说明、任务链接、各任务的耗时或批次分子和分母。

- 按期率只计截止日已经结束的任务。一次验收通过率和返工率均按有验收结论的独立任务计，多次退回只算一次。发布至验收、阻塞和等待按任务取自然时长的中位数。当前待验收等待保留原口径，已处理的送验等待另计每项任务各轮次之和。
- AI 指标按任务和已上报的授权执行批次去重，只读协作会话不覆盖主执行结果。人工介入须匹配批次。案例引用合并任务活动和当前有权核验的知识库引用，同一任务只计一次。无执行上报的批次、未关联任务的反馈不推算。
- 隔离测试后端 52 项、前端 17 项通过，类型检查无报错。包括[指标口径与权限](../../backend/tests/test_project_metrics.py)和[中英文样本展示](../../frontend/tests/project-metrics.test.ts)。本轮没有连接真实项目或客户端。

```sh
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-05/analytics" .venv/bin/python -m pytest -q --tb=short backend/tests/test_{project_metrics,project_risks,manager_workflow,feature04,brief_cutoff,knowledge,execution_status}.py
cd frontend
npm test -- tests/{project-metrics,feature04,manager-workflow,brief-cutoff}.test.ts
node_modules/.bin/vue-tsc --noEmit
```
