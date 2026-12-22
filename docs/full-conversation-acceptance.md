# 全对话需求验收记录

> 本文保留当时的验证记录。当前版本已取消任务工时填报和统计，现行行为见[任务范围和日期筛选](member-task-authoring.md#任务范围和日期筛选)。

后续工时去重、个人待办、任务表单、永久令牌、部署启动说明及布局调整见 [最新验收](overlap-effort-and-interface-acceptance.md)。本页保留此前核验时点。

审计日期：2026-12-11。审计范围：当前项目这段完整对话、根目录两份v0.2 DOCX、当前源码和隔离测试，以及活动SQLite的只读查询。不把历史助手的“已完成”表述当作验收证据。本报告不含原对话中的密钥、邮箱授权码、服务器凭据。

最终复核更新：0012已在活动库迁移；日期投入、权限、远程模式、历史版本与旧管理员合并已完成定向独立验证。视觉页面由主Agent继续核验，本审计不将他人的完成声明代替独立证据。

## 一、总体结论

既有业务主体大体齐备，独立验证了核心、MCP、部署、初始化85项测试，以及总览、弹窗、权限界面等25项前端测试。真实源Excel844行22列逐值比对0差异；843任务、104超链接、21图片、19业务姓名账号和180份独立周报均能核对。

不能笼统声称“所有对话要求均已完成且全部真实联调”：

1. 本轮曾复现的P1在线备份遗漏导入原Excel已修复；隔离回归和真实恢复目录SHA均再次核对通过，当前没有确定性的未关闭P1。
2. 本次最终独立127项后端专项、4项真实撤权反例、30项新增前端测试通过；活动0012、748推算工时、180份新revision及历史不变已核实。
3. 用户自己配置的数据尚未完成：所有Git地址/分支、本地目录、订阅、部署人员/实施负责人等仍待填写；指定收件邮箱未验证。功能存在与实际配置完成必须分开。
4. Docker实容器、真实Anthropic及邮箱OAuth尚无本轮独立真实联调条件。最终页面补验：已用当前罗章成会话打开团队周报v1/v2，确认不再授权误报；新报告显示456小时、137.1%效率。客户项目→实施信息双层弹窗和居中智能助手已实际查看。未逐一验证所有外部服务。

## 二、逐条对话需求清单

状态解释：**已验证**为本次独立代码/测试/只读数据证据；**已实现待运行验收**为代码路径存在但本次未走真实页面/外部服务；**待资料配置**为功能存在而用户真实配置未提供/未验证；**实施中**为本轮另一个Agent正修改；**需修复**为已复现的缺口。

| ID | 用户要求原意 | 真实实现入口/对象 | 独立证据与当前状态 |
| --- | --- | --- | --- |
| R01 | 读取两份文档，先定义架构和代码结构，再完成系统 | 两份v0.2 DOCX；docs/architecture.md；README；模块化task_center | 已直接读取DOCX全部正文/表格并与代码核对。**已验证**；原建议服务端模板已由用户明确改为Vue，属有效后续覆盖 |
| R02 | Python+Vue，本地支持多线程数据库 | backend/FastAPI；frontend/Vue3；core/database.py | SQLAlchemy独立Session，SQLite WAL/check_same_thread=False/busy_timeout；核心并发测试通过。**已验证** |
| R03 | 全部功能完成、本地启动测试，不反复询问其他配置 | main.py、scripts/dev.sh、健康检查、各测试 | 本地运行已有独立服务；本审计不重启他人服务。**已实现待最终运行验收**；不据静态代码宣称容器启动通过 |
| R04 | 第三方Agent在线读取、提交、改状态、新增任务 | entrypoints/mcp/server.py/service.py/tools.py，/mcp | 官方SDK测试含2026/2025协议；独立核心/MCP套件通过。create_task/draft_tasks、read、claim、progress、change_task_status、upload、submit均存在。**已验证**；普通Agent不被赋予发布/验收/部署 |
| R05 | 工单需求/BUG/开发/文件任务、标准、版本、交付闭环 | services.py、TaskForm、TaskDetail、Task/Delivery/TaskReview | 生命周期/退回/必交附件/版本冲突/历史计划等隔离回归存在并通过既有验证；类型字段入口可核对。**已验证（代码与受控测试）** |
| R06 | 原库清除后导入KDocs底部“需求汇总”，以本地Excel为准 | import_workbook.py、imports.py；ImportBatch/ImportRow | 活动库非来源任务0，843任务/844归档行；源哈希与原文件一致。**已验证**；保留维护入口和模型/邮件配置是既有迁入约定 |
| R07 | 表格所有列、状态、人员和附件都保留 | ImportRow.raw、Task.fields.source、File/TaskFile | 本次直接openpyxl逐值比对22列×844行，差异0；104链接；21图片文件。**已验证**；末行无业务内容只归档，不虚构任务 |
| R08 | 按项目/Git地址管理，客户对应Git分支 | Project.git_url、ProjectCustomer.git_branch | 字段、校验、独立客户/分支API存在，相关测试通过。**已验证功能；待资料配置**：实际Git地址0、分支0，不能写成已填好 |
| R09 | 用户本地目录自己设置，每个人每个自己的项目都需配置 | WorkspaceService.status/save_batch、UserWorkspace、WorkspaceSettings、顶部缺失提示 | 权限隔离及批量原子测试通过。**已验证功能；待本人配置**：活动UserWorkspace=0，不能替用户猜目录 |
| R10 | 源用户注册，邮箱自己绑定 | User.username nullable email；identity.py、AccountPanel | 19源人员均姓名登录，邮箱不伪造，初始与换绑验证码流程有测试。**已验证功能；待个人资料**：18人无邮箱 |
| R11 | 罗章成为管理员；指定QQ邮箱绑定 | User.role/ProjectMember.manager；initial-email API | 只读确认罗为admin、已录入指定邮箱、email_verified=False。**管理员已验证；邮箱待本人验证**，不将录入等价于验证 |
| R12 | 姓名登录，统一初始123456，登录后自己改，修复登录失败 | identity.reset_initial_logins；must_change_password；API/security/MCP authenticate | 本次19业务账号username=name；18名未改者的初始哈希验证通过，1名已改且不再匹配初始口令。**已验证**；旧admin已安全删除，最终19个用户均为业务姓名，不覆盖已改密码 |
| R13 | 项目可设多个负责人，负责人能看到全部任务 | ProjectMember.role=manager、manager_ids、managed_project_ids | 普通member全局身份任项目经理可管理该项目测试通过，不提升组织全局角色。**已验证** |
| R14 | 任务负责人一般创建人，支持多个；原研发分工保留 | TaskOwner/owner_ids与assignee_id/TaskCollaborator分离 | 活动843任务owner均包含created_by；多owner/非成员/空列表/不改执行人测试通过。**已验证** |
| R15 | 未分配任务成员也能看并自行认领 | can_access、claim action、MCP claim | 并发两人认领仅一成功，版本/非法状态/跨项目/MCP幂等测试通过。**已验证**；未发布草稿不作为随便可认领的已发布任务 |
| R16 | 进行状态和完成情况随时能看 | 项目最小进度、TasksPanel/Dashboard 30秒刷新 | 代码含可取消刷新，隐藏页面暂停；总览状态/完成时间和计划分开。**已验证（代码/界面计算测试）** |
| R17 | 客户与分支拆开两个菜单 | App /customers、/branches；CustomersPanel | 独立导航与相关SSR/交互测试通过。**已验证** |
| R18 | 编辑框改弹窗、分页调整 | 客户、分支、目录、组织、TaskForm；usePagination、MetricDetails | 受控测试及代码确认默认20、10/20/50/100、跳页/越界修正，编辑不再行内散布。**已验证** |
| R19 | 个人订阅自动发到本人邮箱，负责人可按团队/成员代订，每人一份 | report_subscriptions.py、personal_reporting.py、_process_subscriptions、mail outbox | 自订/代订/交集权限/去重/缺邮箱/撤权换绑/uncertain不重发测试存在并通过原专项。**已验证功能；真实订阅待配置**：活动订阅0，收件未验证，不应声称已在真实自动发送 |
| R20 | 最近两个月生成团队/个人周报看效果 | ReportSnapshot、personal/history、weekly | 只读确认9周每周20份：171个人+9团队=180；通知队列0。**已验证数据**；属于按当前台账回溯，不冒充历史当时留存 |
| R21 | 周报按周维度 | 周一归一化、weekRangeLabel、weekly_totals/task_details | 个人/团队每份一周，非两月合并，周内完成与周外历史完成有测试。**已验证** |
| R22 | 周报有任务明细、完成情况、总计/完成率、预计/实际、效率、逐人分析说明措施 | enrich_weekly_report、WeeklyReportContent、Word/Excel | 代码保留任务全文、明确周内范围和分子分母，narrative/analysis/improvements均存在。**已验证**：新日期推算、手工优先与跨周累计完成效率专项通过 |
| R23 | 周报自然口语、分段，别死搬完整任务说明 | _task_brief、narrative、MetricParagraph | 标题取短名≤28字，正文概述/统计/问题分段，明细不截断；对应回归存在。**已验证（代码）** |
| R24 | 历史已有完成时间，统计区间完成/按期率不要空 | Task.completed_at、effective_completion_time、reporting | 活动807 accepted，其中802有完成日期；原accepted_at不伪造。**已验证**；缺日期5条本身不可算，日期逆序54条属资料异常 |
| R25 | 已完成实际工时按开始/实际完成补齐，周报投入和效率一起算 | 本轮DateEffort/0012及统一有效投入服务 | **已验证**：活动0012的748条可计算、54条逆序、5条缺完成；每日480分钟含首尾自然日，分摊及手工覆盖、北京时间边界测试通过；原手工日志未改，59异常保留待核对 |
| R26 | 完成效率与周投入口径连贯 | 本轮报表效率调整 | **已验证**：独立跨周测试确认“完成任务预计÷其全生命周期累计投入”，周实际投入仍按周切片；分母为空保持无值 |
| R27 | 总览待进行、任务统计、趋势 | Dashboard、dashboard-analysis.test.ts | 10状态指标、8周新增/完成、上周对比、零基线不Infinity、实际日期筛选。**已验证（代码及独立测试）** |
| R28 | 每个统计数字点击看明细 | MetricDetails、MetricParagraph、selectMetricTasks | 总览、报表、周报数字下钻、0值空态及任务/工时不同维度测试存在，待认领导出过滤已修。**已验证（代码与独立前端测试）** |
| R29 | 部署状态/人员、服务器IP账号密码、DB地址账号密码/schema、位置、备份重启更新打包说明，一次维护可改 | Deployment/DeploymentService、DeploymentsPanel | 218档案可核对，字段/版本/显式密码reveal齐全，部署测试通过。**已验证**；系统仅维护说明，不替用户执行SSH/重启/打包 |
| R30 | 根据现有部署说明维护到系统 | deployment_import.py、9份实际文件 | 本次只读解密核验9/9原件SHA与磁盘一致；218档案，259普通字段凭据重复已隐藏，二次幂等测试通过。**已验证**；35服务/基础设施新项目造成当前总81项目、18客户，不是丢失原46/14 |
| R31 | 部署敏感资料仅部署人/项目负责人看 | 部署权限原规则 | 原权限测试通过；但用户后续明确实施信息权限，见R32，不能仍拿旧deployer作为最新授权标准 |
| R32 | 客户档案维护以前的实施资料；只对应实施负责人及项目负责人可看编辑 | 本轮implementation_owner_ids、Customer实施详情复用部署档案 | **已验证**：独立部署测试覆盖仅deployer拒绝、错配拒绝、实施负责人不能调整授权/绑定；公开字段凭据扫描为0。最新权限覆盖R31 |
| R33 | 日期时间yyyy-MM-dd HH:mm:ss | fmtDate/display_time与导出 | 北京时间补零含秒，纯日期保留yyyy-MM-dd；相应独立测试通过。**已验证**；API/存储ISO不等于展示格式不规范 |
| R34 | 助手不在菜单，右下入口，最终必须居中弹窗 | App useAssistantLauncher + el-dialog align-center | 代码确认右下按钮/移除菜单/居中dialog，保留实例和输入，身份变化清理；相关测试通过。**已验证**；旧drawer已被最后指令覆盖 |
| R35 | 整体样式交互逻辑优化，报表/周报整体视觉也优化 | 样式、loading、分页、请求序号、共享报告组件 | 已有响应式/骨架/防旧响应/错误处理基础；**已实现待最终视觉验收**，本轮UI Agent继续实际CUA检查，不应以“整体优化”作无限无条件保证 |
| R36 | 需远程任务仅人工执行，AI仍能读，切换使旧Agent租约失效 | 本轮execution_mode=standard/remote | **已验证**：MCP旧租约/幂等重放和内置LLM缓存重放均拒绝远程执行写入，人工认领允许；执行模式及租约失效专项通过 |
| R37 | 备份恢复完整、原件保留 | operations.create_backup/restore_backup | **已修复并独立验证**：manifestV2纳入ImportBatch引用原Excel，缺失/篡改/越界均失败，恢复原件SHA相同；一次性credentials不进入备份 |
| R38 | 第三方执行完成自动回填，但不自动合并部署 | MCP结果送验、租约、幂等、交付版本 | 工具会送到pending_review，人工验收保留；没有执行仓库命令/部署的后门。**已验证**；工作站自动轮询执行属于原文第二期，不等于MCP本身自动执行 |
| R39 | 仅LLM/邮箱可询问，其他自主完成 | 本轮流程和实现任务 | 本审计没有发出新问题、没有执行真实外发；**流程已遵守**。不以用户“不问”授权伪造未知资料 |

| R40 | 已完成状态统一称呼；暂停任务/暂停项目不计统计，保留原记录可查询 | 本轮Project.status、Task统计/周报/工时/趋势统一活动范围 | **已验证**：专项确认暂停任务/项目含手工投入均排除统计、活动原记录仍可查询；默认active，旧快照逐字保留。导出残留验收指标文案为P2，已告知主Agent同步 |
| R41 | 全站上下错位/报表视觉调整 | 本轮多页CUA复核与样式布局 | **已实现待最终视觉验收**；30项最新前端专项通过；真实多页由主Agent负责，不能用纯CSS变更当已视觉通过 |

| R42 | 对照全部表格修复系统映射差异；源数据本身异常不猜 | 本轮全表映射对账 | **已验证**：独立以只读SQLite连接重新运行逐列/归一化映射及部署密文还原对账，844源行/843任务/218部署差异均0；54逆序、5缺完成保留待核对 |
| R43 | 部署/实施绑定精确项目客户关系，不能只按客户级 | 本轮Deployment.project_customer_id FK→ProjectCustomer | **已验证**：活动218/218精准FK匹配；API创建及变更错配拒绝、无客户拒绝、已有绑定过期撤权均通过；最新客户项目入口30项前端专项覆盖 |
| R44 | 删除旧组织管理员，仅罗为真实组织管理员 | 本轮admin_identity合并服务 | **已验证**：独立读admin_identity全模块与隔离测试；活动旧admin0、总用户19、FK0、MailAccount/Team经理归罗。罗密码hash与迁移前恢复库一致；旧会话/凭证删除，现有目标会话保留 |

## 三、原始DOCX额外验收对照及边界

| 原文范围 | 核对结果 |
| --- | --- |
| 多团队、多项目、跨团队授权、成员职责/技能/容量/请假 | 模型/API/UI与核心/扩展测试存在；真实活动卷迁入后仅1团队是源数据形态，不代表不能建多个。单团队/3项目/跨团队合成验收有旧测试，非在真实库捏造组织 |
| 附件真实类型/宏/外部关系/解压限额、模板固定、必交文件、源默认不共享 | files.py有实际签名、OOXML关系和容量限制；模板/来源/产出分离；必交文件、未分享来源和敏感范围测试通过。首版PDF提文本，扫描件人工补充，OCR原文明确非首期 |
| Agent连续会话/证据/草稿差量/人工字段保护/停止重试 | assistant.py、providers.py、DraftMeta/DraftRevision与受控测试齐备；本人历史会话不会因普通组织admin身份开放 |
| OpenAI Responses、兼容Chat、Anthropic Messages、多模型/密钥隔离 | 适配器与流事件测试实现；实际OpenAI兼容服务有既有本地联调记录，本次审计不重发真实数据；没有真实Anthropic凭据，原文双供应商真实脱敏DOCX验收不能标全通过 |
| SMTP TLS/STARTTLS/授权码/OAuth、账户所有权、允许名单、队列限流、失败与uncertain | 邮件代码具备，1个active/verified发信账户保留；真实OAuth未配置，未验证所有真实提供商；不读取IMAP符合原文要求 |
| 月/年/自选截至日、列表/单条/批量、Word/Excel、公式防护 | reporting/exports和测试具备；新工时版本须重验导出一致及权限，不可仅旧测试通过就默认新版本全通过 |
| 镜像升级备份迁移、非root只读单容器、健康检查 | Dockerfile/compose具备单进程和单卷、非root/只读/cap_drop；本机command -v docker为空，未实测容器重启同卷持久，不声称已验证容器部署 |
| SQLite恢复与容量/配额/异步大导出 | 代码及受控测试具备；原ImportBatch原件恢复遗漏已修复，5项专项和实际恢复SHA核对通过 |
| 20成员、5项目、5000任务 | 原文明确“试点目标，不是验证保证”；可留既有性能报告参考，本审计没有新压测，不将功能测试改称压力测试 |
| 公司SSO、双向KDocs同步、规则自动发布、仓库状态/Webhook、Agent工作站轮询、复杂审批/计薪排名 | 原文明确后续/暂不做；用户后续只前移一次性台账导入和在线MCP，本任务不应把这些列为首期遗漏，也不能宣称已经实现 |
| 原文一个主负责人/单容器服务器模板 | 最新用户改为多负责人及Vue，按最新指令验收；主执行人仍单独保留，未因多人管理负责人混淆工时归属 |

## 四、独立执行证据

### 4.1 本次测试

```bash
PYTHONPATH=backend/src .venv/bin/python -m pytest \
  backend/tests/test_project_workflow_core.py backend/tests/test_mcp.py \
  backend/tests/test_deployments.py backend/tests/test_deployment_import.py \
  backend/tests/test_workflow_initialization.py -q
```

结果：85 passed in 7.66s。本次执行时尚未合入最终日期投入/实施权限/remote代码，不能用于证明尚在修改的新规则。

```bash
npm --prefix frontend test -- tests/dashboard-analysis.test.ts \
  tests/editor-dialogs.test.ts tests/project-workflow.test.ts tests/import-ui.test.ts
```

结果：25 passed，4个文件通过，1.14s；新工时/客户实施/remote/视觉增补由主Agent最终复验。

### 4.2 真实数据只读核对

使用 `sqlite3.connect('file:data/db/task-center.sqlite3?mode=ro', uri=True)`；没有写入、重置口令或修改业务。

- 最终数据库版本0012；foreign_key_check=0。初期integrity_check=ok。
- 843任务，844原始归档行，21图片，任务状态807 accepted/12 cancelled/6 draft/12 paused/3 pending_review/3 todo；无非源演示任务。
- 19业务人员均姓名登录，18个未改初始哈希验证通过，1个本人已改且不再匹配初始口令；最终维护admin已合并删除，罗既有密码hash与备份一致。
- 原Excel每个原始列值（含datetime的ISO序列化）逐行与ImportRow.raw比对，0差异；超链接104。
- 9周原171个人/9团队共180份r1；新增180份r2，r1的id/data逐字与备份完全相同；通知队列0、尝试0，未为生成报告外发。
- 218部署，9原件加密归档可还原哈希；普通部署字段和Customer.description按所有已识别长短凭据规则扫描命中0；脱敏字段259。未打印任何真实凭据。
- 实际用户目录0、Git地址0、客户分支0、部署人员0，属于未填写的真实配置。

### 4.3 P1恢复缺口独立复现

临时目录建立合成SQLite，插入User与ImportBatch，并写入imports/source.xlsx；临时替换operations.engine/DATA_DIR，仅对该临时库调用create_backup→restore_backup。结果：恢复目录原xlsx不存在，backup manifest不含import_sources。临时目录已释放，当前真实库未触碰。

修复关闭：最终operations.py实现manifestV2引用原件；独立执行5项回归（包含正常恢复、缺失、篡改、路径越界、旧manifest缺必需来源拒绝）通过；真实verified-restored-pre-effort/imports原Excel SHA与数据库source_sha256一致。一次性明文.credentials.json未纳入。

### 4.4 最终新增独立验证

- 后端127项：`test_admin_identity.py test_backup_import_sources.py test_date_effort.py test_deployments.py test_personal_reports.py test_weekly_enrichment.py test_mcp.py`，127 passed in 8.62s。
- 从`test_extended.py`独立选取项目撤权、附件/字段撤权、不完整团队授权和异步导出撤权4项，4 passed。周报放宽旧fingerprint后仍重新校验当前全部任务、附件、工时和管理权限，没有放行真撤权。
- 前端`effort-source/customer-deployments/workflow-interactions`三文件，30 passed in 761ms。
- 只读独立源对账：`TASK_CENTER_DATABASE_URL='sqlite:///file:data/db/task-center.sqlite3?mode=ro&uri=true' PYTHONPATH=backend/src .venv/bin/python .agent-tmp/effort-audit/compare_sources.py`；任务映射差异0、原始归档差异0、部署字段/密码还原/精准客户项目关系差异0。未输出凭据。
- 最新活动只读结果见`independent-final-data.json`：0012、用户19、admin0、密码不变、FK0、推算748/逆序54/缺完成5、180r1逐字不变/180r2、218精准绑定、恢复原件SHA一致。
- admin_identity仅允许活跃真实罗管理员非Agent执行；旧账户只能初始化admin；旧认证删除不转移，重复成员/任务owner去重，业务FK/邮件/team所有权迁移后硬删旧用户。未发现需要阻断当前交付的安全缺口。该操作有业务所有权继承行为，为用户明确要求的同人旧身份合并，不视为普通管理员任意查看他人资料授权。

## 五、仍需明确的边界

1. 源资料59条日期异常（54逆序、5缺完成）不能凭空补齐；系统提供有原因/版本校验的日期校正入口。
2. Git地址、客户分支、各成员本地目录、订阅和实施人员无真实资料，功能已实现但配置未完成；指定收件地址待本人验证。
3. 全站真实视觉、居中助手、按周版式、历史版本导出、客户实施详情由主Agent最终真实页面核验，本审计不重复接管浏览器。
4. Docker真实容器、真实Anthropic与OAuth尚未独立实测；原文明确后续功能不提前宣称实现。
5. 已报告P2：导出报表仍有部分accepted相关“已验收/区间验收”标签，最新用户希望状态统一“已完成”；验收动作本身保留合理，需区分。

审计未执行真实SMTP/LLM/SSH、未创建子Agent、未修改实现代码/业务数据/密码、未提交/推送；只在Git忽略的.agent-tmp/下交付本报告和独立验证结果。

## 六、最终补验与修复结果

日期：2026-12-11。以上独立审计保留核验过程；本节为后续补验结果，涉及冲突时以本节及当前实现为准。

- 周报授权误报已修复：历史报告按所捕获的项目、任务、附件和工时重新验证当前权限，不再将创建者身份、无用旧指纹或后来新增的无关项目等同于撤权。真正撤权仍拒绝访问。
- 实际页面使用当前罗章成会话验证团队周报v1、v2均可打开，无需重设密码、删除历史报告或重新生成；v2显示53项任务、34项完成、456小时、完成效率137.1%。
- 已实际检查新周报卡片/报告版式、客户项目与实施信息双层弹窗、居中智能助手；未将代码测试等同于全站每种窗口的视觉保证。
- 导出指标的“已验收/区间验收”统一为“已完成/区间完成”；验收操作及原始来源状态保持可追溯。
- 全量后端295项、前端78项通过，前端类型检查与生产构建通过；最后导出文案调整后再次运行110项报表专项通过。
- 最终在线备份已实际恢复到隔离目录：schema0012、19用户、360快照、807条日期投入状态、原Excel完整且外键错误0。
- 原180份报告不改写，追加180份工时修订。54条完成早于开始、5条缺完成日期保持异常，不编造日期；异常清单保存在本地临时验收目录。
- R03本地启动、R35/R41核心页面视觉补验完成；Docker、真实Anthropic/OAuth、未提供的Git地址/分支/个人目录/实施人员/订阅和本人邮箱验证仍保持待配置或未联调，不标记为全部真实配置完成。

本次未提交或推送代码，未发送新的真实邮件，未向LLM重新传送业务资料，未执行远程部署命令。
