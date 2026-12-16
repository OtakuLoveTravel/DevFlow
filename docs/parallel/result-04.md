# 会话 04 开发活动、证据报告与风险

在共享 master 工作区实现 [F06、F07、F14](session-04.md)。主控已挂载 Web 页面 `/feature-04` 和后端路由，01 的公共分发器已加载工具。F19 归主控，活动写入与 03 的 FlowRef 同事务。未部署、未外发、未访问真实仓库及业务数据。

## 逐项核对

| 项目 | 已实现与合成验证 | 实际边界 |
| --- | --- | --- |
| F06 事件 | 完整 SHA、错误任务号、跨项目隔离、多号待核、重复推送、乱序 CI、手动归属与纠错历史 | 自动匹配仅使用明确任务号，未匹配不进报告 |
| F06 来源 | 项目负责人绑定仓库、停用、重置令牌、接收推送与通用事件，手填继续可用 | GitHub、GitLab、Gitee 按下述负载接入，未在真实平台配置回调 |
| F06 工具 | `record_activity` 和 `link_git_commit` 同一存储逻辑，重放复验权限和租约。实际应用测试从发布、记录、人工送验到人工通过 | 提交不会自动变更任务状态、版本或工时 |
| F07 口径 | 北京时间周一开始，半开区间，个人执行、共同执行或本人有效记录，纯验收排除。任务可见且仍在计划中时显示证据缺口 | 证据按发生时间，状态与下一步取查询时状态，历史查看取保存时内容 |
| F07 查询 | 个人与项目团队日、周、月，送验与通过分列，晨会提纲、历史快照、下载复验、纠错后旧证据快照不可下载 | 复用 reporting 口径，独立入口和手动快照，原报告中心的自动快照、订阅及发信保持原状 |
| F07 输出 | Word、Excel、PPTX 草稿、文本。测试解析 OOXML，Excel 公式前缀按文本写入，MCP 与 Web 个人报告对账 | 未实测 Office 或 WPS 排版。PPT 仅摘要与任务提纲，详细证据见 Word 或 Excel |
| F14 风险 | 阻塞、已逾期、三天内到期、送验等待至少 24 小时、周容量超载、连续两次执行失败、CI 失败或退回。可下钻、停用、按任务版本标记或撤销误报 | 规则是默认业务选择。阻塞开始未知时保留未知，时间比较日不重建历史状态 |
| F14 分析 | 展示本周计划、已验收、缺估时、分母、样本来源。无模型时规则可用，主管确认后可调用原有项目汇总分析 | 未调用外部模型。显示授权范围内样本，无个人排名，真实试点指标未采集 |
| F14 工具 | `get_project_risks` 默认前三条，展开与 Web 逐条对账 | 公共 MCP 分发器已验证，未安装或操作真实宿主 |

## 接入与验收

1. 先应用 [0034 迁移](../../backend/migrations/versions/0034_feature04.py)。本轮迁移在开发时补入 `automated`、`outcome` 列。若使用本轮中途创建的临时数据库，请另建隔离测试库核对最终迁移，避免沿用中间结构。
2. 在「开发活动与风险」选择项目。项目负责人或管理员在「仓库与 Webhook」绑定 `owner/repo`。一个项目内名称标识唯一仓库，跨平台同名仓库须区分。使用 HTTPS，将返回的一次性令牌放在 `X-Gitlab-Token`、`X-Gitee-Token` 或 `X-Activity-Token`，投递到 `POST /api/v1/feature-04/hooks/{source_id}`。GitHub 原生签名另配置服务端环境变量 `DEVFLOW_GITHUB_<source_id>` 和相同的 Webhook secret，校验 `X-Hub-Signature-256`。此独立密钥也需单独轮换。停用来源会拒绝所有入口的该来源写入。
3. 推送包含 `repository.full_name` 或 `project.path_with_namespace`，每条提交含 `id/message/timestamp/url`。支持 pull_request、review、已完成 workflow_run、GitLab pipeline、merge_request、note 与 deployment 的常用字段。未支持的供应商格式和文档、构建、部署、AI 摘要可用下方标准事件适配。单次请求最多 2 MB。声明截断的推送须拆批补录。仅保存证据引用和元数据，不抓取 URL 或保存提交正文。
4. 手动登记选择来源，填完整 SHA 或稳定事件编号和无凭证证据引用。自动匹配支持 TC、TC-DEMO、IMP 和 DF 编号。选中「仅待确认」后可附原因修正。来源、事件 ID 与项目组成唯一键，manual 按登记人隔离。请使用同一绑定来源在多端关联。无绑定时可选择 manual。
5. 进入「证据报告」选择日期与周期。团队范围为所选项目，要求项目管理权限。预览不保存、不发信，显式保存后才会出现在历史中。下载按当前身份重新读取。风险页提供规则开关、反馈和指标来源。

合成通用事件示例

```json
{"repository":{"full_name":"demo/repo"},"activities":[{"event_id":"build-17","kind":"ci","outcome":"failed","occurred_at":"2026-12-14T08:00:00+08:00","message":"DF-42","evidence_ref":"job-17"}]}
```

## API 和插件

统一前缀 `/api/v1/feature-04`。GET `/projects`，项目下 GET `/{project}/activity`、`report?day=2026-12-14&cadence=week`、`briefs`、`briefs/{key}`、`download`、`risks?as_of=2026-12-14`。项目下 POST `source`、`activity`、`activity/{key}`、`briefs`、`rules` 使用登录会话与 CSRF，Webhook 单独验证来源。

- MCP 读取要求 `tasks:read`。个人查询 `get_daily_report(day)`、`get_weekly_report(week_start)`、`get_monthly_report(month_start)` 可加 `project_id`，不填时按授权项目分组。周、月参数用周期首日。团队查询 `team=true` 另需 `tasks:manage` 和项目负责人权限。仅执行凭证限制到本人可执行且有 AI 确认的任务，MCP 范围可能小于网页登录范围。
- `get_project_risks(project_id, as_of, expand?)` 另需 `tasks:manage`，受项目、任务类型和当前可见范围限制。前三项返回 task_id，`expand=true` 返回完整依据。
- 写入另需 `tasks:write`、当前租约，传 `request_id/source/event_id/task_id/lease_id/expected_version/occurred_at/evidence_ref`。通用工具另传 `kind`，可传 `outcome`。Git 工具用完整 SHA 作事件 ID。幂等收据由公共事务维护。
- Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor 共享这些工具契约。仅验证服务器分发与授权，五个真实宿主的安装、调用和操作均待试点。Web 为可用入口。

## 指标口径

截至基准日，排除暂停项目、暂停任务、草稿、取消和不可见项。计划周以截止日为准，当周未送验任务估时合计高于主执行人周容量时提示。缺估时单列。按期率为按截止日完成的已到期任务占全部有截止日且已到期任务的比例。首次通过和返工分母为有审核事件的独立任务，返工分子为发生过退回或验收后退回的独立任务。发布至验收用 publish 和 accepted_at，等待使用当前待验收任务最近一次 submit。阻塞时长使用 block 和 unblock 配对，未关闭且仍在阻塞的记录计算到查询截止。时长按任务取中位小时。

AI 按授权步骤上报的任务和 attempt_id 去重，最后状态 succeeded 计成功，intervention 引用匹配 attempt_id 计介入。案例引用按存在 case 活动的独立任务占范围内任务的比例计算。无上报的批次无法推算，分母为零显示暂无样本。这些指标只描述已采集样本。

## 最终验证与交接

仓库根执行，使用合成 SQLite、独立临时目录与安装好的依赖。

```bash
mkdir -p .agent-tmp/office-dev/04
export TMPDIR="$PWD/.agent-tmp/office-dev/04" PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/04/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest -p no:cacheprovider backend/tests/test_activity.py backend/tests/test_feature04.py backend/tests/test_project_risks.py backend/tests/test_flow_events.py backend/tests/test_daily_reports.py backend/tests/test_personal_reports.py backend/tests/test_report_history_visibility.py -q --tb=short
npm --prefix frontend test -- tests/feature04.test.ts
```

- 后端 101 项通过，含本模块 37 项、0034 升降级和实际应用路由发布 → 重复关联 → 送验 → 人工通过 → 日周月对账。旧报告与活动增量联测通过。
- 前端 Vitest 4 项通过。独立 vue-tsc 类型检查与模块 Vite 构建通过。临时脚本用隔离无头 Chrome 和 FastAPI TestClient 在 390 像素宽度实际点击登记、团队报告、快照及风险页，1 项通过。没有启动生产应用或访问真实数据。
- 实现文件见 [feature04.py](../../backend/src/task_center/feature04.py)、[解析](../../backend/src/task_center/integrations/activity.py)、[模型](../../backend/src/task_center/integrations/activity_store.py)、[报告](../../backend/src/task_center/integrations/evidence.py)、[导出](../../backend/src/task_center/integrations/brief_export.py)、[风险](../../backend/src/task_center/integrations/project_risks.py)、[页面](../../frontend/src/components/Feature04.vue)、[时间线](../../frontend/src/components/ActivityTimeline.vue)、[类型与翻译](../../frontend/src/feature04.ts)。
- 00 接手整体迁移、全量回归和发布决策。01 接手真实宿主联调。当前无公共文件冲突，无提交、推送或部署。
