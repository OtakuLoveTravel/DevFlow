# 会话 04　数据聚合与报告

[总控与接口约定](README.md)　[启动提示词](start-04.txt)　[交接记录](progress.md)

## 全量开发范围

F06 F07 F14 活动采集、证据报告、风险分析全套及用户界面。以下首项保留作为开发记录，最终逐项核对全部工作包。以[总控写入约定](README.md)和[交接记录](progress.md)为准。

## 首项工作

实现按权限读取的 team_flow.py。复用 TaskService，从真实任务生成带队列、阻塞、验收、交付轨迹的最小快照。

**写入边界**　新增 team_flow.py、test_team_flow.py。后续 integrations/activity.py、报告、风险查询。涉及公共文件时向主控提交注册要求。共享 F19、F20 只实现自己负责的层，其他层作为对接条件。

**验收**　验证同一人多任务、等待与阻塞、重复记录、无权限不泄露、空队列完整性、项目隔离。

**隔离目录**　`.agent-tmp/office-dev/04/`。先运行对应失败用例，再实现并复测，交付后报告范围、变更文件、验证命令与结果、未完成条件和后续依赖。

## 对应工作包与后续批次

### F06 开发活动自动归集

- [ ] 新增 `T/test_activity.py`，准备合成提交、重复推送、乱序 CI、错误任务号及跨项目引用。断言一条有效事件、一份证据、零次自动验收。
- [ ] 新建 `B/integrations/activity.py`、`V/ActivityTimeline.vue`，按来源实例与事件 ID 唯一保存。先接试点一个 Git 仓库，再扩至 GitLab、GitHub、Gitee、CI/CD、文档及 AI 摘要。校验来源与项目映射，未匹配进入待核对。
- [ ] 新增 `record_activity(source, event_id, task_id, kind, occurred_at, evidence_ref, request_id)`，`link_git_commit` 使用同一去重逻辑。四端关联同一提交只展示一次，纠错保留历史。停用连接器后可手填，不删除事件。

### F07 有依据的日报周报

- [ ] 扩展 `T/test_daily_reports.py`、`test_personal_reports.py`、`test_report_history_visibility.py`。覆盖周日跨周、仅验收、重复事件、撤权、缺证据、无模型和重复刷新。
- [ ] 复用 `B/integrations/reporting.py`、`stage_reports.py`、`V/ReportsPanel.vue`。新增只读 `get_daily_report(day)`、`get_weekly_report(week_start)`，返回成果、风险、下一步和来源引用。区分只读预览、原有自动快照、导出与发信。
- [ ] 比较四端与 Web 的任务集合和统计周期。先交个人日报，再验证团队、月报、Word、Excel、晨会提纲和 PPT 草稿。模型故障回退规则汇总，下载时复验权限。

### F14 风险简报与交付分析

- [ ] 新增 `T/test_project_risks.py`，覆盖暂停、跨周、缺估时、零样本、权限不完整和重复退回。
- [ ] 扩展 `B/dashboard_analysis.py` 和 `V/Dashboard.vue`。`get_project_risks(project_id, as_of)` 返回触发规则、依据、来源、责任建议和更新时间。先以规则发现阻塞、临期、积压、超载和重复失败，再允许模型解释。
- [ ] 四端查看前三项并下钻来源。用人工计算核对产品设计第 7 节指标及分母，排除个人排名。误报可反馈，规则可停用；模型不可用时保留事实清单。

### F19 公司工位、员工小人、步行交接与实时状态

- [ ] **S0 契约。** 在新增 `T/test_team_flow.py` 固定 DF-1024 的十个合成时点。以 `B/models.py` 的任务、依赖、交付、验收及事件为基线，梳理可直接还原、仅能推导和必须上报的字段。缺失数据返回未知。确认节点、尝试和会话别名保持稳定。
- [ ] **S1 只读版本。** 新增 `B/team_flow.py`，定义 `get_team_flow(project_id, task_id?) → nodes, edges, decisions, as_of, cursor` 与 `get_node_activity(run_id, node_id) → steps, sessions, deliveries, next_actions`。先按已存在分工与依赖显示，不伪造旧任务的会话和接手人。未配置流程也能看责任链。测试无权项目、私有记录、无验收人及多人等待。
- [ ] **S1 办公室。** 新增 `V/VirtualOffice.vue`、`OfficeScene.vue`、`DeskActivity.vue` 和 `frontend/tests/virtual-office.test.ts`。按固定座位渲染桌椅、电脑、工位名牌、员工小人和公共过道。点击工位查看当前任务、每次尝试、会话、交付和接手人。流程图只保留给 F20 编辑。
- [ ] **S1 小人动作。** 独立实现 `frontend/src/officeMotion.ts`。用事件 ID 去重并按员工排队，处理坐姿打字、停手、起身拿文件、沿通道走到桌侧、递交、收件、空手回座。工位、目标停靠点和人物分层，不能穿过电脑或离座后出现分身。帧进度只影响显示。
- [ ] **S1 场景验收。** 原型共 18 个时点、11 次递送。先验证前十个时点的七次递送。林悦分两次交办，阿拓和小岚分别送测，小测退回后端，阿拓再次送测，小测向周宁送验。检查任一时刻暂停、恢复、倍速、历史跳转、窄屏、键盘、减少动画、断联停手、重复事件和无人接单。禁用动画后，文本列表和 Web 确认仍能独立使用。
- [ ] **S1 多任务工位。** 在 `get_node_activity` 区分当前、交接、排队、等待、已交付和数据完整性。回放七张任务单，新增 DF-1026、DF-1027 的四次送测与送验。确认阿拓回座后排队 2 → 1、小测回座后 1 → 0 且仍在工作，详情队首次序和总数同步。点击任意工位、暂停、倍速和回看均不产生额外出队。
- [ ] **S1 空闲与唤醒。** 10:55 核验五位员工均显示「摸鱼中」和手机、小鱼动作。11:00 仅林悦收到新单后恢复工作。负向测试涵盖队列非空、等待依赖、待确认、断联、部分可见及旧事件重放，不得误标空闲。减少动画时保留文字和计数。
- [ ] **S2 增量。** 新增 `B/flow_events.py` 及迁移，按事务写入业务事件引用，事件 ID 唯一，读快照和游标保持一致。`list_flow_events(run_id, cursor, limit)` 按授权返回增量。覆盖断线补拉、重复乱序、游标过期、撤权清屏、历史只读、重放不产生副作用。复用 F06 活动证据，F05 对待办去重。
- [ ] **S3 会话。** 扩展 `B/agent_runner/` 与交互插件可用上报入口。`report_step_event(request_id, run_id, step_id, attempt_id, session_alias, kind, summary, occurred_at)` 另由凭证、绑定和适用租约校验。测 30 秒续报、90 秒信号过期、旧设备在线但会话失联、重连、旧尝试迟到和不支持上报的宿主。运行事件不自动计工时。
- [ ] **S4 管理。** 在 `V/Dashboard.vue` 加按项目、员工、角色、工具、会话及等待时长下钻，验收一人多岗位、多个会话部分阻塞、脱敏大屏和回放。实测 10 人、30 会话、5 个主管视图下 P95 展示延迟与主管定位耗时，报样本量和源端时间。
- [ ] **回退。** 逐级停用推送、增量、动画和看板，保留手动刷新及原任务详情。关闭观察能力不能中断正在运行的任务。撤权时立即停止展示，不能回退到无权的历史缓存。
