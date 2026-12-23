# 研发任务中心：项目架构与代码结构

日期：2026-12-11。状态：已获用户批准并完成首期实现；实际验证与限制见 [验收记录](acceptance.md)。下文保留架构决策依据。

**2026-12-23 实现补充**　[系统界面导览](screenshots.md)按当前页面说明入口。下文保留首期架构，虚拟办公室的读模型和环境数据见[第 10 节](#10-入口与接口边界)。

## 1. 依据与目标

依据根目录《研发任务中心-需求文档-v0.2.docx》《研发任务中心-技术设计-v0.2.docx》，并应用本轮补充：

- 使用 Python + Vue 技术栈，替换原设计的服务端模板。
- 本地数据库须支持多线程访问。
- 首期提供在线 MCP，第三方 Agent 可读取任务、新增任务、修改授权字段与状态、上传成果并自动送验。
- 原设计阶段先定义架构与代码组织；用户随后授权完成实现及本地测试。

系统服务一个组织下的多个团队、项目和成员，以同一工单承载需求、缺陷、开发、文件任务。Web、内置 Agent 和第三方 Agent 操作同一套任务、权限、附件和审计记录。

## 2. 架构选择

| 方案 | 特点 | 结论 |
| --- | --- | --- |
| FastAPI 模块化单体 + Vue SPA + SQLite WAL | 一个服务、一个镜像、本地数据卷；接口与业务逻辑统一 | 推荐，符合轻量部署和在线 MCP 的要求 |
| Python 微服务 + 独立数据库及队列 | 支持独立扩容，但增加部署、事务与维护成本 | 首期不采用 |
| Python 服务端模板 | 部署简单，但与本轮 Vue 要求不符 | 不采用 |

开发采用前后端分离；交付采用前后端合包。Vue 编译产物由 FastAPI 提供，生产浏览器、REST API、对话流和 MCP 使用同一域名。前端与 MCP 都是业务服务的适配入口，不自行实现状态机和数据权限。

```mermaid
flowchart TD
    U[主管与成员浏览器] --> V[Vue 3 工作台]
    V --> R[REST /api/v1]
    V --> S[Agent SSE]
    A[第三方 Agent] --> M[在线 MCP /mcp]
    A --> F[受控文件上传接口]
    R --> C[统一身份与权限 / 应用用例]
    S --> C
    M --> C
    F --> C
    C --> D[任务领域规则与状态机]
    C --> DB[(SQLite WAL)]
    C --> FS[本地文件与快照]
    C --> O[持久化作业与通知队列]
    O --> J[同进程调度器]
    J --> SMTP[授权 SMTP / OAuth2 邮箱]
    C --> P[OpenAI / Anthropic 适配器]
```

## 3. 技术栈

| 部分 | 拟选技术 | 使用约束 |
| --- | --- | --- |
| 后端 | Python 3.12+、FastAPI、Pydantic | 一个 Uvicorn 进程；异步处理网络流，阻塞工作进入有界线程池 |
| 数据访问 | SQLAlchemy 2、Alembic、SQLite | 同步 Session 按用例创建，不在线程或请求间共享 |
| 前端 | Vue 3、TypeScript、Vite、Vue Router、Pinia | Composition API；按业务模块组织 |
| 界面 | Element Plus，ECharts | 中文管理端；甘特视图按同一计划查询生成 |
| HTTP 与流 | fetch 封装、SSE 事件解析 | 支持取消、错误结构、恢复游标；不在浏览器存供应商密钥 |
| MCP | 官方 Python SDK，Streamable HTTP | 依赖版本锁定后，用真实客户端验证协议兼容性 |
| 文档 | python-docx、openpyxl、pypdf | 解析有界；不执行宏、不调用 Office |
| 调度 | 同进程调度循环 + SQLite 作业表 | 数据库是作业事实来源，重启后可恢复；不依赖纯内存后台任务 |
| 测试 | pytest、HTTPX、Vitest、Playwright | 重点覆盖业务规则、权限、并发、真实页面和 MCP 契约 |
| 构建 | uv / pyproject.toml，pnpm，Docker 多阶段构建 | 实施时生成并提交锁文件，不使用浮动 latest |

上述为架构选型；当前锁定依赖、本地兼容性及真实服务验证情况见 [验收记录](acceptance.md)。

## 4. 功能模块与责任

| 模块 | 职责与必须保留的规则 |
| --- | --- |
| identity | 本地账号、登录会话、密码散列、账号禁用、Agent 身份与凭证吊销 |
| organization | 团队、项目、成员关系、项目授权、职责技能、容量、请假和可用性 |
| tasks | 需求、工单、缺陷、开发任务和文件任务，结构化字段模板、主负责人及协作者、里程碑、计划版本、状态机、改派延期取消 |
| deliveries | 阻塞、交付版本、测试及提交证据、退回与针对版本的验收、实际上线登记 |
| files | 来源/模板/产出分类、不可变文件版本、解析证据、敏感级别、任务权限与配额 |
| recommendations | 项目权限与可用性硬过滤，技能、负载、日期冲突评分；解释原因并记录人工覆盖 |
| office | 按可见任务、账号与团队关系安排工位，重放交接，独立获取部署城市的时钟和天气 |
| reporting | 项目看板、甘特图、周期统计、日报与周月报快照、Word 导出、周月报 Excel 明细 |
| notifications | 个人发信账号、验证、路由、发信限流、通知出站队列、重试及不确定发送处置 |
| agent | 私有会话、历史消息、流式生成、停止重试、证据引用、草稿修订、人工字段保护、模型配置 |
| automation | 第三方 Agent 授权、任务执行租约、幂等请求；不执行仓库命令 |
| operations | 在线备份恢复、迁移、存储容量、健康检查、日志与审计策略 |

所有模块通过应用服务协调事务；跨模块禁止直接写对方表，查询可通过明确的只读查询服务完成。初期不创建通用插件框架或自建事件总线。

## 5. 后端代码结构

以下为目标目录，按实施切片逐步创建，空目录不预建。

```text
boosting-efficiency-with-ai/
├── 研发任务中心-需求文档-v0.2.docx
├── 研发任务中心-技术设计-v0.2.docx
├── README.md
├── docs/
│   ├── architecture.md
│   ├── mcp-contract.md
│   ├── acceptance.md              # 实施前补充逐项验收和来源映射
│   └── operations.md              # 配置、启动、备份、恢复
├── backend/
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── alembic.ini
│   ├── migrations/versions/
│   ├── src/task_center/
│   │   ├── main.py                # app 工厂、生命周期、入口挂载
│   │   ├── bootstrap.py           # 依赖装配、用例与适配器注册
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── database.py        # engine、Session、PRAGMA
│   │   │   ├── unit_of_work.py    # 事务提交及回滚
│   │   │   ├── principal.py       # 当前人/Agent 与授权范围
│   │   │   ├── errors.py
│   │   │   ├── security.py
│   │   │   ├── clock.py
│   │   │   └── logging.py
│   │   ├── modules/
│   │   │   ├── identity/
│   │   │   ├── organization/
│   │   │   ├── tasks/
│   │   │   │   ├── models.py      # SQLAlchemy 数据映射
│   │   │   │   ├── schemas.py     # 输入输出 DTO
│   │   │   │   ├── policies.py    # 对象级权限
│   │   │   │   ├── domain.py      # 状态与字段不变量
│   │   │   │   ├── service.py     # 事务用例，所有入口共用
│   │   │   │   ├── repository.py
│   │   │   │   └── queries.py     # 带权限的列表/统计查询
│   │   │   ├── deliveries/
│   │   │   ├── files/
│   │   │   ├── recommendations/
│   │   │   ├── reporting/
│   │   │   ├── notifications/
│   │   │   ├── agent/
│   │   │   ├── automation/
│   │   │   └── operations/
│   │   ├── entrypoints/
│   │   │   ├── api/v1/            # 路由只做协议解析与用例调用
│   │   │   ├── mcp/
│   │   │   │   ├── server.py
│   │   │   │   ├── auth.py
│   │   │   │   ├── tools/         # tasks、files、deliveries、recommendations
│   │   │   │   └── resources.py
│   │   │   └── scheduler.py
│   │   ├── integrations/
│   │   │   ├── models/            # provider 接口、OpenAI、Anthropic
│   │   │   ├── mail/              # SMTP 与 OAuth2 token 适配
│   │   │   ├── documents/         # DOCX、PDF、文本解析
│   │   │   └── exports/           # Word/Excel 渲染
│   │   └── static/                # 镜像构建时复制 frontend/dist
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── contracts/
│       ├── concurrency/
│       └── fixtures/
├── frontend/
│   ├── package.json
│   ├── pnpm-lock.yaml
│   ├── vite.config.ts
│   ├── src/
│   │   ├── main.ts
│   │   ├── app/                   # router、layouts、权限导航
│   │   ├── api/                   # HTTP、生成类型、SSE 客户端
│   │   ├── components/            # 通用上传、筛选、状态、证据展示
│   │   ├── composables/
│   │   ├── stores/                # 登录态与团队/项目上下文
│   │   ├── features/
│   │   │   ├── auth/
│   │   │   ├── workspace/         # 主管总览、我的任务
│   │   │   ├── organization/
│   │   │   ├── tasks/             # 列表、详情、表单、交付验收
│   │   │   ├── timeline/          # 甘特和里程碑
│   │   │   ├── reports/
│   │   │   ├── assistant/         # 会话、流输出、可编辑草稿
│   │   │   └── settings/          # 邮箱、模型、MCP 凭证、运维
│   │   ├── types/
│   │   └── styles/
│   └── tests/
├── tests/e2e/
├── scripts/                       # 正式维护的初始化/开发/备份入口
├── deploy/
│   ├── Dockerfile
│   ├── compose.yaml
│   └── .env.example
└── .agent-tmp/                    # 一次性脚本与验证记录，Git 忽略
```

模块较小时保留 service/schemas/models/policies 即可，规则复杂后再拆 domain/repository；避免只为分层制造透传代码。业务模块不导入 FastAPI、MCP SDK 或 Vue 类型。

## 6. 数据模型

| 域 | 核心表 |
| --- | --- |
| 身份与组织 | users、web_sessions、teams、team_members、projects、project_teams、project_members、member_profiles、availability_periods |
| 任务 | tasks、task_collaborators、task_dependencies、milestones、field_templates、task_plan_versions、task_events、task_reviews |
| 执行交付 | work_logs、deliveries、delivery_files、task_leases |
| 文件 | files、task_files、file_parse_jobs、file_evidence、file_access_grants |
| Agent | agent_principals、agent_credentials、agent_grants、idempotency_records |
| 内置对话 | conversations、conversation_grants、messages、generation_runs、generation_events、drafts、draft_revisions、model_providers、model_configs |
| 邮件与报表 | mail_accounts、mail_account_team_grants、notification_outbox、notification_attempts、report_subscriptions、report_snapshots、export_jobs |
| 运维 | audit_events、background_jobs、backup_manifests |

关键约束：

- tasks 必须含 project_id、owner_team_id、version、状态、类型与标题。草稿允许负责人、验收人、标准、日期等不完整，并返回 missing_fields；发布时强校验负责人、验收人、验收标准、交付要求及适用计划字段。承诺日期按任务适用性允许为空，按期率排除无承诺日期的任务。主责团队须获项目授权。
- 四种任务使用公共表和按类型校验的结构化字段，常用过滤字段建独立列；不把所有字段塞进任意 JSON。
- task_plan_versions 保存每次原始与调整计划及原因；交付和验收记录不可覆盖旧版本。
- 既有工时列和记录保留在数据库中，仅用于兼容旧档案。当前任务、报告、邮件和插件不再录入或计算工时。
- UTC 时间戳持久化，业务日期单独 DATE；周报与统计按 Asia/Shanghai 切分，区间统一为左闭右开。
- 状态、关系、幂等键设数据库约束。
- 关键复合索引覆盖项目/团队/负责人 + 状态 + 日期；任务编号全组织唯一，跨团队汇总按任务 ID 去重。
- 会话消息、交付和审计保留 actor_type/actor_id，Agent 另存 on_behalf_of_user_id；不伪装成人工操作。
- 文件存随机存储键、SHA-256、真实类型、大小、版本和来源权限，不使用用户文件名拼接磁盘路径。
- tasks 是所有入口的唯一工单实体，status=draft 时也使用相同 ID。drafts 仅为一对一草稿元数据（来源会话、人工锁定字段），draft_revisions 保存不可变快照；Web、模型与 MCP 均更新同一工单及修订。发布只转换已有工单状态，不复制创建第二张；同一消息/草稿来源有唯一关联，防止重试重复生成。

## 7. SQLite 多线程与事务

SQLite WAL 支持多连接并发读取以及读写同时进行，但同一时刻只有一个写入者。本方案满足本机多线程访问，不宣称支持并行写事务或多实例横向扩展。[SQLite WAL 官方说明](https://www.sqlite.org/wal.html)

- 数据库位于本机持久卷 `/data/db/task-center.sqlite3`，不放 NFS/SMB。
- 启动初始化 WAL；每条连接启用 foreign_keys、busy_timeout（默认 5 秒）、synchronous=FULL。连接池设有界上限。
- 每个请求或后台用例拥有独立 Session；一个同步事务整体在同一工作线程完成。设置 check_same_thread=False 不能替代 Session 隔离。
- 有竞争的状态更新采用短事务、版本条件更新；需要读取后排他决策时使用 BEGIN IMMEDIATE。禁止在事务中等待模型、SMTP、上传或文档生成。
- 冲突返回 VERSION_CONFLICT；锁等待到期返回可重试的 STORAGE_BUSY。只有完整回滚、具有幂等保障的用例才有限重试。
- Web、MCP、调度器更新同一实体时都执行同一版本检查；进程内锁不能作为唯一正确性保证。
- 单进程运行一个调度器；后台作业仍以数据库租约保护，避免重启重投和误启动实例争用。
- 20 成员、5 项目、5,000 任务是待测目标；实施时验证并发领取、提交、验收与批量导出期间的响应，记录实际延迟。

## 8. 状态机与事务边界

```text
draft → todo → in_progress → pending_review → accepted
                    ↑              │
                    └── 退回 ──────┘
draft / todo / in_progress / pending_review → cancelled
```

| 操作 | 授权主体 | 事务内必须完成 |
| --- | --- | --- |
| 发布 | 授权主管/项目负责人，普通 Agent 无权 | 验收字段、主责与项目权限、任务/计划、审计、通知入队 |
| 开始/进度/阻塞 | 主责或明确授权执行者 | 版本校验、合法转换、事件；阻塞为独立标记 |
| 送验 | 主责或授权执行 Agent | 校验交付材料、创建交付版本、转待验收、事件；失败全部回滚 |
| 退回/验收 | 指定验收人/授权主管 | 校验具体交付与任务版本、保存理由及评审、状态；退回通知入队 |
| 改派/延期/取消 | 授权主管/项目负责人 | 保存原因、旧新归属或计划、递增版本及审计；通知新旧主责 |

自动提交修改表示第三方 Agent 回填结果、链接、测试证据及文件并送验。任务中心不自动修改仓库、不合并、不部署。上线实际状态另记，不能替代验收。

## 9. 权限与身份

采用角色权限 + 对象属性权限：角色决定操作，团队/项目/任务关系决定数据范围。组织管理员管理系统和授权，读取敏感任务或他人会话仍需显式审计授权。

- 主管只管理授权团队和项目；项目负责人权力限定到获授项目。
- 成员查看自己负责或参与的任务；项目进度视图单独返回最小字段，不暴露个人评议和他人附件。
- 默认成员不可读取来源附件；分享按具体文件显式授权。模板固定发布版本；产出归交付版本。
- Agent 独立身份，按项目、任务类型、主体、scope、到期时间约束；吊销和成员退出立即收回权限，历史保留。
- 列表查询先过滤权限；详情、附件、统计、导出生成与下载均复核权限。导出权限变更后不可继续下载旧缓存。
- Web 使用 HttpOnly/Secure/SameSite 会话 Cookie 和 CSRF；MCP 使用独立 Bearer 凭证，不接受 Web 会话代替 Agent 身份。

## 10. 入口与接口边界

在网页 `/office`，[VirtualOffice.vue](../frontend/src/components/VirtualOffice.vue) 分开读取任务与环境。两个请求均需登录。[办公室接口](../backend/src/task_center/office_api.py)沿用当前用户的身份和可见范围。

| 请求 | 数据与用途 | 更新方式 |
| --- | --- | --- |
| `GET /api/v1/team-flow` | 任务、交接、节点和工位。网页未限定单个任务时还会补充账号名册 | 页面可见时约每 5 秒同步，重新连接时以最新快照为基准 |
| `GET /api/v1/office/environment` | 服务器时间、部署城市、可用时区和可选天气 | 前端按 `refresh_in` 秒刷新。服务进程共享缓存，天气失败时仍能读取任务 |

[部署配置与天气缓存](../backend/src/task_center/office_environment.py)只使用服务端配置。前端[计算当地时间和光照](../frontend/src/officeEnvironment.ts)，[安排工位](../frontend/src/officeRoster.ts)并根据可见事件[播放动作](../frontend/src/officeGait.ts)。查看历史不会修改任务状态。接入客户端时，按[插件契约](mcp-contract.md)查询授权项目的工位和节点。

| 入口 | 主要路径 |
| --- | --- |
| Web 静态入口 | `/`、SPA 页面路由 |
| REST | `/api/v1/auth`、`teams`、`projects`、`members`、`tasks`、`files`、`reports`、`exports`、`settings` |
| 内置 Agent | `/api/v1/conversations`，消息生成/停止/重试及 SSE 事件 |
| 在线 MCP | `/mcp`，正式协议的 tools/list、tools/call 等，由 SDK 处理 |
| Agent 文件接口 | `/api/v1/agent/uploads`、受控文件下载，身份与 MCP 相同 |
| 运维 | `/health/live`、`/health/ready`；受权运维页面展示队列、备份和容量 |

REST 和 MCP 不提供任意数据库更新接口；改派、延期、送验、验收使用明确命令。REST 公共错误含 code/message/request_id/details；MCP 映射为结构化工具错误。鉴权 HTTP 状态与协议错误分开处理。

在线 MCP 的工具、流程和并发约定见 [MCP 接口契约](mcp-contract.md)。

## 11. 附件、内置 Agent 与模型

- 上传先落临时区，校验单文件/数量/总容量/文件签名/压缩展开大小，成功后登记 ready 文件；失败清理临时文件，不产生空交付。
- 首期解析 DOCX、TXT、可提取文本 PDF。拒绝宏和可执行内容，外部引用不解析；扫描 PDF 标记需人工补充。
- 证据定位用 PDF 页码、DOCX 段落/标题/表格单元格；未实际分页的 DOCX 不虚构页码。
- 文件原文和解析结果使用相同权限；敏感材料外发默认拒绝，需供应商与项目策略共同批准。
- 会话保存实际供应商、模型、消息与事件序号；前端断线重连读取既有结果，不隐式重发生成请求。
- Provider 统一 text_delta/tool_start/draft_preview/complete/error，OpenAI Responses 与 Anthropic Messages 的事件转换留在适配器。
- 草稿有 revision 和人工锁定字段，后续模型只能建议差异；部分批量发布采用逐条幂等结果，失败项仍保留草稿。
- 停止取消网络调用，保留部分输出；重试新建 generation_run，沿用逻辑写操作幂等键。模型故障不影响手工操作。
- 管理员设置供应商允许域名、模型白名单、超时、并发上限；密钥来自环境或密钥文件，不回显、不同供应商不静默降级。

## 12. 通知、统计与导出

- 发布业务事务只写 outbox；事务提交后调度器发信。失败不回滚任务，队列状态可见。
- 项目获准发件账号优先于团队默认账号；入队固定路由，发送前复核。不擅自借用其他邮箱。
- 邮箱由所有者授权并验证，测试仅发本人；支持 SMTP TLS/STARTTLS 和授权码，以及需现代认证的 OAuth2 适配。SMTP 目标允许名单，凭证加密主密钥独立于数据卷。
- 超时无法判断是否发出标记 uncertain，人工核对；明确失败才按策略重试。
- 周报以团队、北京时间周次、截止时间形成不可变快照；每收件人唯一投递键，补跑只生成缺失周期，不重复发。
- 有效任务排除取消与草稿；项目进度为已验收/有效任务。验收数按验收日统计。按期率只取已验收且有承诺日期任务，展示原承诺与改期口径。
- 周报、月报、年报、自定义截止日期复用统一查询与统计服务；不自动排名。
- Word 用于汇报，Excel 用于明细。导出保留筛选、区间、时区、生成时间及附件索引；用户文本单元格强制按文本保存，避免公式执行。
- 大导出进入持久化作业，绑定生成者、授权范围和数据截止点；成品按保留策略清理。

## 13. 部署与运行

一个 Compose 服务，默认一个 Uvicorn worker。镜像构建阶段分别编译 Vue 和安装 Python 依赖，运行阶段不需要 Node、Office、Redis 或数据库服务。

```text
/data/db/            SQLite 与迁移状态
/data/files/         已登记文件
/data/tmp/           上传及解析临时文件
/data/snapshots/     报表快照与导出
/data/backups/       待复制的备份包
/run/secrets/        数据卷外的模型/邮件/加密密钥，只读挂载
```

非 root、只读镜像、可写数据卷、不挂 Docker socket。生产经公司 HTTPS 反向代理，仅内网/VPN 可访问。开发建议前端 5173、后端 8000，Vite 代理 `/api`、`/mcp`；最终端口以配置为准。

备份在短暂冻结文件登记/删除的协调窗口内建立数据库在线备份与文件清单快照，然后复制不可变文件并核验 SHA-256；清理器跳过被快照引用的文件。备份复制到独立受控位置。恢复时核验清单和数据库完整性，并演练新数据卷启动。

升级先备份后迁移，失败终止启动并保留旧卷；破坏性迁移通过恢复旧镜像与备份回退。存储告警、解析失败、SMTP 失败、生成超时及 DB busy 都有可定位的 request_id；日志不含密钥和附件全文。

## 14. 功能覆盖与实施顺序建议

| 切片 | 文档需求来源 | 交付验证 |
| --- | --- | --- |
| 账号、团队、项目与任务派发 | 需求 §2/4/16，设计 §3/4/14 | 两队三项目、跨团队成员、非共享数据越权拒绝 |
| 文件、交付验收 | 需求 §5/6/10 | 模板固定、缺文件拒绝、退回再送验、改派保留历史交付 |
| 在线 MCP 自动回填 | 本轮补充，设计 §6/8 | 真实客户端读取/新建/领取/更新/送验；竞争与重放只成功一次 |
| 邮箱、通知、周期周报 | 需求 §8/17/18，设计 §7/15/16 | 两个发件账号路由隔离、失败不回滚、同周期不重发 |
| 看板、甘特与所有导出 | 需求 §8/9/10 | 跨周/月/年、延期/取消/退回样例对账，导出权限与公式防护 |
| 多模型对话与草稿 | 需求 §7/13–15，设计 §11–13 | 两供应商、证据、流恢复、停止重试、人工字段保护 |
| 运维和容量 | 设计 §2/8/9 | 并发测试、容器卷持久化、迁移失败保护、独立恢复演练 |

这是架构层切片，不是已批准的实施计划；下一阶段按上述规则补齐验收清单及细任务，再进入编码。

## 15. 默认策略与后续边界

- 原文档提及的公司 SSO、KDocs 一次性导入、规则自动派发、工作站定时订阅、仓库同步和绩效评议流程属于后续扩展；在线 MCP 任务读写及执行租约已按本轮要求前移到首期。
- 第三方 Agent 可以自动新增草稿、更新授权进展、上传成果、送验。新增后直接发布需后续明确授予低风险规则，默认仍由主管发布；验收、改派、取消不授给普通 Agent。
- 默认本地身份、人工发布、测试邮箱、合成材料；真实人员职责、上线入口、邮箱、模型、文件数据策略由部署配置提供。
- DOCX、XLSX、PPTX、PDF 无单独上传大小上限，其他单附件默认 20 MiB、单任务 20 个文件、总存储默认 10 GiB，均为建议配置值，须在实施验收中覆盖边界；审计和文件保留期限由管理员配置，未设置时不自动销毁历史。
- 不在任务中心运行任意 Shell、Git 或第三方 Agent 进程。第三方 Agent 在自身已授权工作区执行，再通过 MCP 回传证据。

## 16. 外部技术依据

- [SQLite WAL 与并发限制](https://www.sqlite.org/wal.html)
- [MCP Streamable HTTP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)
- [MCP HTTP 授权](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)
- [FastAPI 进程部署](https://fastapi.tiangolo.com/deployment/server-workers/)
- [Vue 官方工具链](https://vuejs.org/guide/scaling-up/tooling.html)
