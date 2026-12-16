# 执行、会话与接续

[05 任务书](session-05.md) · [实现和验证](result-05.md) · [流程模板](contract-06.md) · [接续技能](../../skills/devflow-handoff/SKILL.md)

## 接入点

- Web 入口为 `/feature-05`。00 已注册 `feature05.router` 和页面，01 已接入 MCP 扩展、`handoff.guard_claim` 和 `guard_write`。00 在 TaskService._mutate 拦截 pending 交接，在 action 调用 `orchestration.guard_transition`。请保留这四个检查点。SQLite 迁移 0035 新增执行事件、交接证据、流程实例、节点索引、操作回执五张表。模板定义由 0036 提供。
- `execution_status.public_execution_status(db, task_ids, actor)` 仅接受已授权任务集合，再过滤本人执行归属和项目。值仅含 state，可能为 unknown、pending、leased、inactive、expired、revoked、invalid、failed。leased 只证明租约有效。
- `execution_status.public_session_status(db, task_ids, actor)` 返回任务 ID 到会话摘要列表的映射。每个步骤、尝试、别名取最后一条事件，含 run_id、step_id、attempt_id、session_alias、state、current、occurred_at、received_at、summary、cursor、source。run_id 为任务 ID。无上报省略，运行信号超过 90 秒或失租显示 unknown。旧客户端不依据心跳生成工作信号。办公室按已有可见集合调用，事件查询不续租、不计工时、不改变进度。
- Web 读取使用 `GET /api/v1/execution` 和 `GET /api/v1/execution/{task_id}`。写入同一详情路径使用 POST、登录 Cookie、CSRF、request_id、expected_version 和 action。第一次返回 impact 与 confirmation，核对后原参数附 confirmation 再 POST。10 分钟未确认或对象、尝试、授权、策略、交付、前置状态发生相关变化时重新读取。完成后相同请求重放返回原结果。操作由当前本人重新判权，不允许管理员代操作别人的设备。
- MCP 工具通过公共分发器认证、校验输入范围、写事务和幂等。查询工具为 get_execution_status、list_available_agents、get_handoff。写工具为 report_step_event、save_handoff、confirm_handoff_stop、receive_handoff、confirm_execution_stop。所有执行写入需当前任务版本和请求号，除接收端重新领取外还需原有效租约。使用 get_execution_status 的 binding；主别名之外，observer_aliases 允许同一持租端代报至多四个已关联旁路会话。旁路失败不触发任务失败路径，不单独授予租约。不得转发凭证、会话原始标识、内部对话及本机路径。
- report_step_event 的 kind 支持 starting、running、waiting、stopping、stopped、succeeded、failed。occurred_at 必须带时区，迟到、超前或旧尝试拒绝。可选 cost 仅传当前尝试累计实报金额，字段为 amount_micros 整数、currency（CNY、USD 或 EUR）、source（provider_usage 或 provider_invoice）。页面展示执行端报告的最新累计值，不校验外部账单，无依据不填。

## 使用与回退

1. 在「执行与交接」选一个进行中或待开始任务。项目经理可用「建议拆解并保存模板」按项目内技能与当前负荷生成分析、前端、后端、测试数据、回归、文档、人工验收方案。核对人员后保存，在「材料与知识」修改模板。建议不启动设备。选择模板再确认时，05 在写事务内调用 06 的 preview_flow，未就绪或旧版本拒绝。实例固定快照，非出口步骤建立独立子任务，最终人工验收沿用根任务和指定验收人。已启动实例不跟随模板修改。
2. 先发布无前置的子任务，后续由主管选择「发布就绪步骤」。all 需要全部验收；any 需要至少一条验收并人工处理其他未选分支至已关闭。验收后退回只修改选中任务，旧回归结论不能跨新版前置成果复用。重新送验走原任务详情，最终关口要求指定真人。停用模板只影响新实例。
3. 个人客户端使用原 start_here 确认、指定设备排队或订阅领取。按设备能力、活跃授权及当前负荷筛选，先核对项目目录、仓库与分支。设备在线不代表运行中。取消排队无法停止已领取任务。紧急回退先在「管理设备」暂停新领取，逐一核实在途任务。旧端冻结后保存并核对证据，交接工具的操作顺序见[技能](../../skills/devflow-handoff/SKILL.md)。历史 ready 版本漂移时，本人按当前要求复核同一提交后恢复，或由本人、授权项目管理员核实停机和同步后终止交接。终止保留历史证据并解除交接限制。
4. 同一项目同一责任人的并发按已运行、未过期定向排队和拟启动节点中最低上限检查。最终根任务不占子任务名额。工作区别名按项目忽略大小写检查。超时从当前开始、恢复、退回或确认重试起按服务端时钟计算。在读取、写入和执行端下一次检查时生效，无独立定时派单。主会话失败或超时阻断继续写入，发起停止。收到停机回执或人工核实后，主管按策略选择人工恢复、限额内重试或退回具体已验收前置成果。重试超限转人工，退回时暂停当前分支，待前置复验后再恢复。任何路径均不自动启动他人设备。
5. 可选 Runner 配置 `report_step_events: true` 打开会话检查及信号。工作端检查按 30 秒限频；CLI 仅对当前监督进程持有的真实绑定子进程续报。无人调用检查点且无法观察进程时允许信号过期。CLI 另设 `allow_controlled_stop: true` 才允许在本人设备请求终止监督器启动的子进程。默认不终止。仅运行设备心跳不会上报会话。
6. 本机 local-files-v1 收到停止请求时，control.json 的 allowed 关闭并附 stop_challenge。工作端或本机操作人确认所有写进程退出、实际提交已推送后，在同一运行目录提供 stopped.json，包含匹配的 run_id、thread_id、stop_challenge、commit 以及显式 stopped=true、pushed=true。Runner 核对实际工作区干净、HEAD 与本地 origin 跟踪引用一致，CLI 另核对其持有的进程已退出，之后才转发 confirm_execution_stop。退出本身不产生停机回执。无法验证、监督器重启丢失子进程对象、工作区有未同步修改或网络不可用时转人工核实。回执不代替远程仓库核实。已停止作业按既有 Runner recover 流程归档，再由主管确认恢复或重试。

## 宿主边界

| 宿主 | 可用入口 | 验收范围 |
| --- | --- | --- |
| Codex | 已授权 MCP、工作会话检查、Web | 合成分发与 Runner 测试，真实会话待验 |
| Claude Desktop | 已授权 MCP、Web | 桌面待验。CLI 合成测试不能证明 Desktop 执行 |
| CodeBuddy IDE | 已授权 MCP、Web | IDE 待验，不继承 CLI 进程控制 |
| CodeBuddy Code CLI | 本人监督器、已授权 MCP、Web | 合成子进程与停止检查，真实客户端待验 |
| Cursor | 已授权 MCP、Web | 真实跨端接续待验 |

没有发现工具时回到 Web。交互凭证不得通过 receive_handoff 绕过本人确认。只读宿主仅按权限查看，未完成真实跨端验收前不启用无人值守接续。
