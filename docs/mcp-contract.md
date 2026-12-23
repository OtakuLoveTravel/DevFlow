# 在线 MCP：第三方 Agent 任务接口契约

日期：2026-12-11。状态：已实现并通过官方SDK及实际HTTP验证，详见 [验收记录](acceptance.md)。关联：[项目架构](architecture.md)。

本页记录任务订阅和执行接口。要操作团队、项目、客户、实施配置等网页业务，请参考[按本人账号授权和调用](plugin-frontend-actions.md)。旧凭证不会自动增加这些权限。平台操作通过 `platform_catalog`、`platform_query`、`platform_execute`、`platform_receipt` 四个工具提供，[验证范围](parallel/verification-member-ux.md)单独记录。

## 1. 目标与接入

第三方 Agent 不需要操作网页，即可在线发现任务、读取要求和模板、领取执行、回填进展与产出、提交验收、新增后续任务。以 `https://<内网域名>/mcp` 提供真正的 MCP Streamable HTTP，不把普通 REST 接口命名为 MCP。

以官方 SDK 支持的正式协议版本为准，目标验证 2026-07-28 与既有 2025-11-25 客户端的兼容路径。新旧传输在会话与流处理上存在区别，按 SDK/协议适配，不手写混合协议。业务租约、幂等记录与任务版本不依赖 MCP 协议会话。[MCP 传输规范](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)

服务支持 tools/list、tools/call、resources/list 和 resources/read，提供只读插件页面资源，但所有关键能力都由工具提供。Origin/Host 允许名单、HTTPS、请求大小与速率限制在入口执行；未带 Origin 的非浏览器客户端仍须鉴权。

## 2. Agent 身份与授权

所有成员均可在「系统设置 → 订阅凭证」创建独立 Agent 身份，绑定本人、已授权项目范围、允许任务类型、scope 与有效期。普通成员仅可查看、创建、轮换和吊销代表自己的凭证，管理员代建的本人凭证也在本人列表中；只有组织管理员可查看全部或代表其他有效成员创建凭证。

执行权不得超过代表成员及发行人当前有效授权；自建凭证不要求主管角色。凭证所属按`user_id`判断，不能借`created_by`访问其他成员凭证。凭证明文仅在创建或轮换时显示一次，列表不返回密钥或摘要，数据库保存摘要。有限期、永久有效、轮换、过期、停用和立即吊销规则继续生效。

支持预配置有限期或永久 Bearer token，供支持自定义授权头的第三方客户端连接。这是内网预配置接入，不宣称完整实现 MCP OAuth 授权发现。标准 OAuth 互通作为单独适配：资源元数据、资源 audience 校验及受控授权服务器对接，不把个人邮箱 OAuth 与 MCP OAuth 混为一谈。仅支持 OAuth 自动发现的客户端在该适配完成前不纳入首期兼容名单。[MCP 授权规范](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)

| scope | 能力 |
| --- | --- |
| tasks:read | 读取授权任务及必要上下文 |
| tasks:create | 新增任务草稿及批量草稿 |
| tasks:manage | 按代表成员当前权限发布、开始、修改、验收完成；须同时有tasks:read |
| tasks:claim | 领取、续租和释放自己的可执行任务 |
| tasks:write | 更新执行字段、进度和阻塞，开始执行 |
| platform:account | 本人单独授权，按当前账号使用[平台操作目录](plugin-frontend-actions.md)，不能给他人代签 |
| files:read / files:write | 读取已授权文件/上传任务产出 |
| results:submit | 创建交付版本并送验 |
| workbench:claim | 本人 Codex 交互配对专用，允许直接领取和批量送验。独立 Key 和 OAuth 不可申请 |
| recommendations:read | 对授权项目推荐责任人 |

scope 与对象授权同时成立才允许操作。任务 ID、文件 ID、lease_id 都不是授权凭证。普通执行scope不授予发布或验收权；独立tasks:manage仅委托成员已有的操作权，不增加成员角色或跨项目权限。

## 3. 工具清单

| 工具 | 主要输入 | 结果/规则 |
| --- | --- | --- |
| list_projects | cursor、limit | 仅返回 Agent 获准项目，不暴露组织全体名单 |
| list_tasks | project_id、customer_id、status[]、cursor、limit | 需tasks:manage和tasks:read；成员真实可见任务与Key项目/类型授权的交集，包含未确认草稿 |
| publish_task | request_id、task_id、expected_version | 需tasks:manage及本人发布权限，不确认AI执行 |
| edit_task | request_id、task_id、expected_version、patch | 需tasks:manage及本人编辑权限；执行范围变化撤销AI确认及旧租约 |
| start_task | request_id、task_id、expected_version | 需tasks:manage及本人开始权限；不授予编码授权或执行租约 |
| complete_task | request_id、task_id、expected_version、delivery_id、reason（可选） | 需tasks:manage及本人验收权限；只验收最新交付，不允许普通执行者自验收 |
| get_workbench | view、phase、project_id、customer_id、q、cursor、limit | 插件每页默认 5 条，counts 保留各阶段总数。按 next_cursor 继续读取 |
| list_my_tasks | project_id、status[]、updated_since、cursor、limit | 返回本人获准执行的任务、有效租约、当前版本、派发状态和下一页游标 |
| request_run | task_id、device_id、expected_version、request_id | 交给本人在线订阅，pending 表示已排队。设备预检后另行领取 |
| get_task | task_id | 字段、标准、计划、协作者、可读附件索引、最新交付、allowed_actions |
| list_task_events | task_id、after_event_id、limit | 事件增量，用于轮询同步；无权时不泄漏事件存在性 |
| create_task | request_id、task | 新增 draft，返回 task_id、task_number、version |
| draft_tasks | request_id、project_id、drafts[] | 每条带 client_item_id；批次校验后原子创建，重复请求返回相同映射 |
| update_task | request_id、task_id、expected_version、patch、lease_id（发布后必填） | 草稿可更新获准字段；发布后只准执行说明、证据等白名单，禁止改负责人/计划/标准 |
| recommend_assignees | project_id、task_id 或需求字段 | 仅返回获准项目候选、原因、并列标记；不派发 |
| claim_task_direct | request_id、task_id、expected_version | 在当前对话领取普通任务，固定 15 分钟，不新建会话，不支持指定设备、接力或接手交接 |
| submit_results_batch | request_id、items[] | 已授权的普通任务，每批 1 到 20 项，按输入顺序返回每项送验回执 |
| claim_task | request_id、task_id、expected_version、lease_seconds | 原子获取执行租约；必须是已分配给代表成员且允许 Agent 执行的任务 |
| renew_claim | request_id、task_id、lease_id、lease_version、lease_seconds | 仅当前持有人续租，返回新 lease_version 与到期时间 |
| release_claim | request_id、task_id、lease_id、lease_version | 释放租约，任务不因此变成未开始 |
| update_progress | request_id、task_id、expected_version、lease_id、progress、note、blocked_reason、blocked_until | 原子更新；进度范围 0–100，阻塞不改变主状态 |
| change_task_status | request_id、task_id、expected_version、lease_id、target_status | 只准 todo→in_progress；pending_review 必须用 submit_result，accepted 必须由有验收权的成员或其显式委托的complete_task完成 |
| get_file_text | file_id、cursor、limit | 按权限返回有界文本、证据定位和解析状态；敏感策略仍生效 |
| prepare_upload | request_id、task_id、lease_id、filename、size、sha256、content_type | 创建短期 upload_id 与同源受控上传路径，不返回服务器磁盘路径 |
| complete_upload | request_id、upload_id、lease_id | 校验实际文件和指纹后返回 ready 的 file_id；不能伪造完成 |
| submit_result | request_id、task_id、expected_version、lease_id、summary、file_ids[]、links[]、test_evidence、worklog_ids[] | 原子新建交付版本并转 pending_review；必交文件缺失拒绝 |

共享任务的可见性与可执行性分开；能读取不表示能领取。任务的主执行人以及共同执行人列表中包含的成员，均可在scope和项目授权允许时领取执行；仅负责人/验收人/管理身份不授予执行权。上表参数为语义契约，最终 JSON Schema 由 Pydantic 生成，并通过契约测试固定。

## 4. 通用字段与返回

- ID 使用不可预测的字符串；显示编号如 TC-000123。
- 每个写工具必须传 request_id，建议 UUID；不可用自然语言标题代替。
- 修改任务必须传 expected_version；当前版本由 get_task 或上次写响应获得。
- claim 之后，执行性任务变更和送验必须带有效 lease_id；人类主管操作不被 Agent 租约阻挡，但会使旧任务版本失效。
- 草稿新增与编辑不要求租约。已发布任务的 update_task、产出上传全流程、进度及送验均要求当前执行租约；上传 ID 绑定 lease_id，失效后不得登记文件。首期 MCP 上传仅用于已发布任务的产出，计划材料由主管 Web 上传并显式授权 Agent 读取。
- MCP create_task/draft_tasks 创建真实任务草稿；内置助手的建议先独立暂存，人工确认后才创建真实任务草稿。普通草稿留在任务列表，发布只改变状态，不另建任务。
- 精简任务发布不要求补填验收人、交付要求或验收标准。验收人未设置时采用首位任务负责人，缺少负责人时采用创建人。录入任务可设置 `due_date`，开始日期默认取创建日期。交付与验收沿用实际业务时间。
- 租约默认 15 分钟，允许 1–30 分钟；建议到期前 5 分钟续租。租约维护只更新租约版本，不无故改变任务内容版本。
- limit 默认 50，上限 100；游标含稳定排序位置，更新同步采用时间戳与 ID 组合，避免相同时间丢记录。
- 成功返回结构化 data、request_id，任务写操作同时返回新 version、状态和相关事件 ID；读取只返回白名单字段。

示例为 `tools/call` 中的工具参数，不是直接发往 `/mcp` 的完整协议报文：

```json
{
  "name": "submit_result",
  "arguments": {
    "request_id": "4c5ca532-c5d0-43b0-86d9-6a0395902820",
    "task_id": "tsk_example",
    "expected_version": 7,
    "lease_id": "lease_example",
    "summary": "已完成修复，附提交及测试证据，申请验收",
    "file_ids": ["file_example"],
    "links": [{"kind": "commit", "url": "https://git.example/repo/commit/example"}],
    "test_evidence": "已执行项目规定测试，详细结果见附件",
    "worklog_ids": ["work_example"]
  }
}
```

工具结果示例：

```json
{
  "ok": true,
  "request_id": "4c5ca532-c5d0-43b0-86d9-6a0395902820",
  "data": {
    "task_id": "tsk_example",
    "version": 8,
    "status": "pending_review",
    "delivery_id": "delivery_example",
    "delivery_version": 2
  }
}
```

## 5. 幂等、并发和失联

1. 幂等唯一键为组织 + Agent 主体 + 工具名 + request_id；保存规范化参数散列及结果。
2. 同一个键、相同参数返回第一次结果；不同参数返回 IDEMPOTENCY_KEY_REUSED，不能静默覆盖。
3. 权限和身份在重放前重新校验，已吊销/失权者不能通过结果缓存取得旧数据。
4. 幂等结果与任务变更在同一数据库事务落盘。客户端超时后用相同 request_id 重试，不另生成 ID。
5. 创建任务及交付的幂等记录与业务记录一同保留；不可因短期清理导致旧请求重复创建。临时上传请求按上传生命周期清理。
6. 领取使用数据库原子条件更新，比较持有人与到期时间；两 Agent 同时领取只能一个成功。首次领取可原子把 todo 转为 in_progress。
7. 租约过期允许重新领取，不把已完成的历史事件回滚。旧租约不能继续写或送验。
8. 改派、取消、账号禁用与授权撤销立即使租约失效。主管验收与重复提交均比较任务/交付版本。
9. 写请求断线不代表回滚；重试查幂等结果。外部网络调用不进入持锁事务。

## 6. 文件传输

小文本通过 get_file_text 读取；二进制通过 MCP 工具返回的受控上传/下载路径处理，不在 MCP 参数中传大段 base64。

prepare_upload → 用相同 Agent Bearer 对受控端点上传 → complete_upload → submit_result 引用 file_id。上传 ID 绑定主体、任务、用途、大小和到期时间；每一步复核权限。产出文件必须 ready 且归当前任务，其他任务 file_id 不可挪用。

下载同样使用授权 HTTP 请求或有时效、绑定身份的句柄；不暴露公网静态链接。第三方客户端需具备普通 HTTP 文件上传能力；纯 MCP 文本客户端可提交文本和链接，但无法完成要求必交二进制文件的任务，接入验收须说明这一点。

## 7. 第三方 Agent 标准流程

```text
读取获准项目及自己的任务
  → get_task，读取标准与获准附件
  → claim_task，获得租约和新任务版本
  → 在 Agent 自身授权工作区执行，定期续租/回填进度
  → 上传文件、登记提交链接和测试证据
  → submit_result，状态进入待验收，租约结束
  → 主管退回时读取原因并重新领取、生成下一交付版本
```

发现后续工作时通过 create_task/draft_tasks 创建可追溯草稿，携带来源任务关联；主管确认发布。重复轮询不自动领取、不触发外部代码执行。自动新增与自动提交不授予自行验收权限。

## 8. 错误约定

| code | 客户端动作 |
| --- | --- |
| UNAUTHENTICATED / CREDENTIAL_EXPIRED | 重新配置或刷新授权，不反复执行写操作 |
| FORBIDDEN / NOT_FOUND | 停止访问；无权对象统一不泄漏详情 |
| VERSION_CONFLICT | 读取当前任务，理解差异后以新 request_id 发起新决策 |
| LEASE_CONFLICT / LEASE_EXPIRED | 不继续执行性写入；检查当前持有人，按规则重新领取 |
| INVALID_TRANSITION | 按 allowed_actions 操作，不盲目重试 |
| VALIDATION_ERROR / REQUIRED_FILE_MISSING | 修正字段或上传材料后用新 request_id 提交 |
| IDEMPOTENCY_KEY_REUSED | 恢复原参数，或为新的业务动作生成新 ID |
| STORAGE_BUSY / RATE_LIMITED | 按 retry_after 有界退避，以相同 request_id 重试 |
| FILE_REJECTED / QUOTA_EXCEEDED | 报告具体原因，保留任务和已有交付 |

业务错误通过 MCP 工具错误返回结构化 code、request_id、retryable、details；鉴权/协议格式错误使用对应 HTTP/MCP 错误通道。堆栈只进服务端脱敏日志。

## 9. 接入验收

- 用支持自定义 Bearer Header 的真实第三方 MCP 客户端完成发现、读取、新建、领取、进度、上传、送验闭环。
- 分别验证约定的新旧协议客户端；未验证版本不声称兼容。
- 并发两次领取/送验只成功一次；超时重放不重复新增任务、交付或通知。
- 过期租约、旧 version、吊销凭证、跨团队任务、未分享附件、外任务 file_id 均拒绝。
- 新建默认 draft；Agent 无法把 accepted 作为任意状态写入，也不能借 update_task 改验收标准。
- 服务重启后任务、租约、幂等结果、交付与审计仍可读取；客户端按已有状态恢复。
- 以上均为后续实施验收要求，当前未执行接入测试。

## 9. 永久令牌与执行范围

关闭成员的网页登录不会吊销独立的 MCP 凭据，也不会自动释放现有任务租约。签发人和代表成员的项目授权仍会复核。停止外部自动执行时请显式吊销凭据或撤回授权。只读成员不能使用代理执行。[查看登录和交接说明](organization-and-login.md#停用登录后会发生什么)

在「系统设置 → 在线MCP → 创建Agent凭证」选择“永久有效”。API创建时传 `permanent:true`，不同时传 `expires_in_days`；未选择永久时保留默认7天及1–90天范围。永久令牌返回 `expires_at:null`、`permanent:true`，仅创建和轮换时一次性返回明文，数据库只保存摘要。

轮换接口不传有效期字段时保留原截止时间或永久模式，不静默延长有限令牌。可显式传 `permanent:true` 切换永久，或传 `permanent:false, expires_in_days:7` 切回有限。永久令牌没有日历到期日。手动吊销、改为只读角色、首次改密限制、成员或发行人项目授权撤销均继续生效。执行租约和上传凭证仍按原期限失效。

工时登记接口和相关工具已移除。早期令牌里的 `worklogs:write` 不再授予操作能力。

`list_my_tasks` 仅返回代表成员本人作为主执行人、共同执行人的任务，以及本人创建的草稿；不按管理员、主管、项目负责人或任务负责人身份扩大范围。所有角色的自动执行权限遵循同一限制，不返回项目公共待认领池。独立tasks:manage的管理读取按文末成员任务管理规则处理。支持状态筛选读取本人执行历史。远程人工任务可读，Agent仍不能领取和执行写入。

同一归属检查覆盖任务详情、活动记录、执行与进度、租约、送验、任务附件文本及原件下载，含显式来源文件授权。改派或移除共同执行关系后立即失去对应任务访问权限，幂等回放同样重新检查。网页端管理员的全部任务视图不受该MCP限制影响。


## 共同执行人与租约持有人（2026-12-11）

`list_my_tasks` 和 `get_task` 包含：`assignee_id` 为本人的任务、`collaborator_ids` 包含本人的共同执行任务，以及本人创建的草稿。不能因为“主执行人不是本人”而遗漏已明确分配的共同执行任务，管理员也遵循同一执行归属规则；项目和scope限制仍生效。

主执行人和共同执行人均可按 `allowed_actions` 领取、续租、回填进度和送验。领取不改动已有主执行人。租约表的 `assignee_id` 表示本次实际执行租约持有人，可能是共同执行人；后续操作校验该持有人、凭证和任务实时执行成员关系。同一任务仍只有一个有效租约，其他执行人的Agent须等待或报告冲突，不能同时重复领取/送验。

移除共同执行关系、改派、取消、停用凭据或撤销授权后，详情、事件、附件及执行写入立即按当前权限检查，旧租约和幂等重放不能绕过。自动客户端也须识别 `collaborator_ids`，不能仅筛 `assignee_id`。没有新增业务表或迁移。

## AI自主执行的人工确认（0018）

自动执行入口的MCP任务权限在本人执行/共同执行关系之上再取人工AI确认交集；无论管理员或普通成员，`list_my_tasks`、`get_task`、事件、附件和执行写入只提供`ai_execution_confirmed=true`且`ai_instructions`非空的任务。未确认或远程任务返回未授权，不再作为可自动处理的待办下发。旧任务不自动确认。

创建草稿不授予AI执行权限，也不进入订阅；创建时可以关联已授权材料并取得新增回执，后续任务材料读取仍需对应任务确认。Agent和模型无权调用确认动作或直接写AI字段，自动执行入口不能修改已经人工确认的目标/执行范围；用户显式委托的edit_task可按成员编辑权限修改，并撤销原AI确认。人员在网页编辑范围后原确认撤销；撤销、远程切换、说明修订使旧租约失效。Runner需求摘要包含确认和详细说明，按新说明重新验证后才允许送验。人类确认入口及字段见[AI确认说明](task-ai-confirmation.md)。

## 成员任务管理与自动开发的边界（2026-12-14）

任务管理必须由用户明确委托；自动订阅仍使用list_my_tasks，只扫描本人执行或共同执行且人工确认AI执行的任务，不自动发布草稿或调用complete_task。提交成果仍使用submit_result，要求有效租约及结果授权，止于pending_review。管理读取不等于执行授权；不能通过tasks:manage自行确认AI执行。

本人可在系统设置 → 订阅凭证 → 权限，为原Key增加tasks:manage，密钥不变。该操作使用人类登录和CSRF保护的PATCH /api/v1/agent-credentials/{id}/scopes，提交scopes和expected_scopes；仅本人或组织管理员可修改，Agent Bearer不可调用。旧Key不自动增加权限；移除scope使该Key现有租约失效，增加scope不撤销原租约。所有任务操作继续记录代表成员及Agent凭证审计。

## 插件与审校扩展

详见[插件安装指南](agent-plugins.md)。原自动执行订阅沿用 v1 清单、个人凭证和既有 MCP 工具。无需追加工作台权限。

- 持有 `workbench:read` 时，`get_workbench` 返回按权限区分的 `ui://devflow/workbench/v2/{mode}-r2113` 工作台。支持执行、创建和验收视图。新建草稿仍检查创建权限。
- `create_task_intent` 生成短期请求。网页端核对登录身份、任务版本与相关交付版本，由本人提交 `POST /api/v1/workbench/intents/{id}/confirm`。仅打开链接不会执行。已验收退回使用 `return_accepted`，要求有权管理任务或为原验收人，且填写原因。
- `workbench:execute` 配合执行权限使用。未委托直接领取时须由本人确认本轮领取。交互工作台可在租约内检查交付、回报与送验。审校提示 `quality_warnings` 可省略，至多 10 条，每条至多 150 字符。旧客户端仍可按原字段送验。

没有工作台权限时，`list_my_tasks` 的 `_meta.ui.resourceUri` 指向按权限区分的 `ui://devflow/workbench/v1/read-r2113` 或 `ui://devflow/workbench/v1/drafts-r2113`。通过 `resources/list` 和 `resources/read` 获取 HTML。读取时重新校验凭证范围。UI 不能替代工具的权限校验，密钥不进入页面。

仅本人账号工作台使用 `ui://devflow/platform/v1-r2113`。宿主应使用当前工具声明的资源地址。旧版缓存地址仍须符合当前凭证的权限。

定向派发的目标设备可从 `list_my_tasks` 的 `dispatch.requested_at` 读取派单时间。本人其他开发或缺陷任务占用同一工作区时，`dispatch.available` 为 false，详情可返回 `waiting_for_workspace`。领取时发生同类冲突返回 `WORKSPACE_BUSY`，保留原派单。没有取得租约时不得启动开发会话。

`submit_result` 新增可选的 `delivery_review`，提供时应为 1 至 500 个字符的非空白字符串。描述本轮实际审校内容、改动和未核实项。迁移 0026 按交付版本保存自述及系统生成的 `delivery_review_hints` 提示列表。旧版记录不推断已审校。该字段不替代验证证据，不增加验收权限。

## Codex 直接领取和批量送验

- 新配对通过 `can_work=true` 和 `can_claim=true` 单独启用。已有 Codex 交互配对仅本人可在网页通过 `PATCH /api/v1/agent-credentials/{credential_id}/scopes` 更新，传 `expected_scopes` 及 `scopes`。允许调整 `tasks:create`、`tasks:dispatch`、`workspace:read`、`workbench:author`、`workbench:decide` 和 `workbench:claim`，保留原执行权限和项目限制。操作审计记录权限变化，撤销直接领取时结束对应的有效租约。
- `workbench:claim` 不包含确认 AI 或验收。本人已委托 `workbench:decide` 并指定 AI 处理任务时，可先调用 `apply_task_decision(action=authorize)` 并核对返回的新版本。领取仍检查任务归属、AI 授权、当前版本、设备状态、依赖、派单、接力、交接与租约冲突。
- `submit_results_batch` 每项传 `task_id`、`expected_version`、`summary`、`test_evidence` 和 `delivery_review`，可附 `links`、`worklog_ids` 和 `quality_warnings`。已有本轮普通租约须传 `lease_id`。含附件时先领取，上传并用只读 `review_delivery` 审校，再传 `lease_id` 和 `file_ids`。无租约且无附件时在该项事务内领取，用领取后的新版本送验。批次写入期间只复查交付说明，避免锁内解析附件。
- 参数结构错误或重复任务 ID 整批拒绝。业务校验逐项处理，失败回滚该项新领取和送验，原来持有的有效租约保留。返回 `submitted`、`failed` 和 `items`。成功项含 `task_id`、`ok=true`、`version`、`status=pending_review`、`delivery_id` 和 `delivery_version`。失败项含 `ok=false`、`code` 和 `message`，`REVIEW_REQUIRED` 还带 `quality_warnings`，须按提示核实。
- 同一批网络重试复用相同 `request_id` 和参数。重放前复核当前凭证及成功项访问权。修正失败项后仅对这些任务使用新编号发起新批次。单项送验和接力送验仍使用 `submit_result`。

## 2026-12-16 办公室与扩展工具联调

网页的[虚拟办公室](office-floor.md)可汇总当前可见范围。插件需要按授权项目查询，在文本宿主中可直接说明任务号、阻塞原因和下一位接手人。墙钟、角色外观、手部动作和天气没有对应的任务写操作。

`get_team_flow(project_id, task_id?)` 返回单一授权项目的工位、当前与其他并行任务、队列、等待、待认领、交接、节点、依赖、决策和快照游标。用节点的 run_id 和 id 调用 `get_node_activity(project_id, run_id, node_id)` 查步骤、会话、交付版本和下游。两者均只读，发现和执行都要求 tasks:manage 与 tasks:read，并再次核对项目、任务类型和本人权限。普通插件使用 get_workbench 查看本人工作，勿为查看工位扩大管理授权。Web 入口 `/office` 对应 `GET /api/v1/team-flow`，依登录用户权限过滤，个人租约摘要仅本人可见。页面每五秒刷新，租约不能证明会话活跃。历史记录没有执行器上报时不补造。

扩展注册与联调见[工具契约](parallel/contract-01.md)、[客户端矩阵](parallel/client-matrix.md)与[执行约定](parallel/contract-05.md)。以实际凭证的 tools/list 为准。合成数据通过协议测试不代表真实宿主、设备或跨端执行验收通过。
