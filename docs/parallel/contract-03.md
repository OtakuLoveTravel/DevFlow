# 03 收件箱、排期与增量接入

[任务书](session-03.md) · [验证结果](result-03.md)

## 主控与部署

- 已核对主控通过 FastAPI 的 include_router 挂载 [feature03.router](../../backend/src/task_center/feature03.py)，前端路由为 `/feature-03`。需保留路由 lifespan，单进程每 60 秒检查一次。设置 `TASK_CENTER_DISABLE_SCHEDULER=1` 可关闭定时器。按项目现有方式升级至迁移链末端，0033 注册消息表和业务触发器，0034 提供证据活动表，0035 提供流程运行记录。
- [快照](../../backend/src/task_center/team_flow.py) 必须在同一读事务内取得游标。MCP 快照及增量均传 `cursor_owner=credential.id`，Web 使用当前会话成员。不可跨凭证、项目、任务类型复用游标。
- [消息页面](../../frontend/src/components/Feature03.vue) 直接调用 `/api/v1/feature-03`。写请求携带已有会话的 CSRF 头。无额外公共 store。01 的工具注册器加载三个只读扩展，不发放写权限。任务确认继续用已有任务详情和 create_task_intent。
- 三个企业机器人默认关闭。管理员可在服务端私有环境配置 `DEVFLOW_BOT_FEISHU`、`DEVFLOW_BOT_DINGTALK`、`DEVFLOW_BOT_WECOM`，仅传对应机器人的 hook ID、access_token、key，固定 HTTPS 域名，不填完整 URL。仅支持无需额外签名的机器人。配置后由管理员在收件箱开启摘要、在规则中选择渠道。摘要只有命中数量，群内看不到任务标题和人员。不要在测试环境配置真实令牌。

## 操作与回退

1. 消息与待办按本人身份、任务角色、状态和任务版本重算。网页同一任务只列一行，标题下归并原因。「更多」在行内展开每条消息的来源、时间、处理和单条已读、稍后或恢复操作。展开不修改状态。新分派被依赖或流程汇合阻止时只提示阻塞。已读和延后一小时只更新本人消息。打开时重新核对，失效返回 409。已关注任务可在执行期间继续显示。设置页免打扰以北京时间整点计，起止相同表示全天不免打扰，夜间可跨日。仅延迟外部摘要，收件箱继续可读。
2. 规则试算不写库。支持每日或每周生成未发布普通草稿、每日到期检查、状态进入检查和周期摘要。时区使用 IANA 名称，周一为 0，按本地时区整点后首次调度执行。状态规则首次检查当前匹配任务，此后按新增状态事件筛选。暂停项目跳过，权限失效停止规则，不追补过去日期。任务类型固定 development，不确认 AI、派发、领取或记录工时。
3. 发送前落库 sending，超时或响应不明记 unknown，不自动重发。运行记录可人工核对，发送中超过五分钟才能确认。可停单条规则、静音单个渠道或关闭全部企业摘要。现有邮件投递记录只读，原渠道继续核实。关闭事件轮询后仍能手动刷新。
4. 排期与动态可切换看板、截止日历、甘特视图。冲突按同一项目内主执行人的闭区间重叠计算，无开始日期按截止日当日计。选择可管理且有截止日期的任务，确认平移天数及理由。最多 100 项，遇到失权、版本变化、活动租约或非法日期整批回滚。详情沿用原任务页。

## 接口与客户端约定

| 接口 | 输入和行为 |
| --- | --- |
| GET /notifications | cursor、filter、limit，可选 group_tasks。返回 items、total、summary、next_cursor。支持 all、unread、later 和消息类别。列表变更后 409 重取 |
| POST /notifications | id 和 action，支持 open、read、later、restore |
| GET 或 PUT /preferences | push、quiet_start、quiet_end、following、muted，按成员保存 |
| POST /preview、GET 或 POST /rules | 试算、列表和保存。修改传 ident 和 version。启停使用 POST /rules/{id} 并传 version、enabled |
| POST /runs/{id} | received 为人工核对结果，无重发副作用 |
| GET 或 POST /schedule | 按 project_id 读看板，写入 versions、days、reason 和 project_id |
| GET /events | run_id 为项目 ID。初次返回 snapshot、as_of、visible_ids、next_cursor。续拉传 cursor、limit，返回 items、has_more。每页 1～200 条 |

网页传 `group_tasks=true`，limit 表示任务组数。服务先按当前用户的可见范围与分类筛选，再以任务 ID 归组。无任务 ID 的消息按消息 ID 各自占一组。items 仍为逐条消息，组内条数不限于 limit。同名任务互不合并，同一任务不会跨页。total 统计消息数，summary.tasks 为去重任务数，summary.unread 为未读消息数。未传参数及 MCP 继续逐条分页。两种模式的游标互不通用。

MCP `get_notifications` 需要 workbench:read。点击前传 notification_id 重读，过期后重新拉取。返回的 url 为 Web 相对路径。`get_schedule_conflicts` 需要 project_id，可传 start、end 两个 ISO 日期。`list_flow_events` 与 Web 事件接口参数一致。后两者均需 tasks:manage 和 tasks:read。所有工具对凭证项目和任务类型重新取交集。

事件以事务内分配的 seq 递增，允许源时间乱序。id 为 TaskEvent ID 或 activity 加活动 ID 及版本，current 为读取时的任务摘要。客户端按 id 去重、按 seq 排序，不用历史事件覆盖当前状态。每次先按 visible_ids 清理已失权任务。游标落后超过 100000 个引用或范围变化时返回 CURSOR_EXPIRED。前台 5 秒、后台 60 秒，断线保留截至时间，401、403 清屏。F06 仅引用当前归属和版本的活动，不返回原始证据内容。停用增量不影响原任务动作。
