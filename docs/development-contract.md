# 并行实施接口契约

> 本文保留当时的设计约定。当前版本已取消任务工时填报和统计，现行行为见[任务范围和日期筛选](member-task-authoring.md#任务范围和日期筛选)。

所有路径相对仓库根。Python 包 backend/src/task_center。主 Agent 拥有 core、models.py、services.py、api.py、main.py；其他 Agent 不改这些文件，有需求发消息。

## 共享基础

`core/database.py`: Base (DeclarativeBase), SessionLocal, engine, get_db() dependency, init_db(); 配置环境 `TASK_CENTER_DATA_DIR` 默认根目录 data；`TASK_CENTER_DATABASE_URL` 可指定测试 DB。

`core/security.py`: `Principal(id: str, role: str, name: str, agent_id: str|None=None, scopes: list[str]=[], project_ids: list[str]=[])`; `get_principal(request, db=Depends(get_db))` Web dependency；`principal_for_user(user)`；`require_manager(principal)`；密码 hash/verify。

`core/errors.py`: `AppError(code, message, status=400, details=None)`。

`models.py` SQLAlchemy 模型：User(id,email,name,password_hash,role,active,email_verified,skills JSON,weekly_capacity int,available bool)；Team(id,name,manager_id,default_mail_account_id nullable)；TeamMember(id,team_id,user_id,role)；Project(id,name,description,mail_account_id nullable)；ProjectMember(id,project_id,user_id,role)；ProjectTeam(id,project_id,team_id)；Task(id,number,title,type,priority,project_id,owner_team_id,assignee_id nullable,acceptor_id nullable,status,version int,description,acceptance_criteria,estimated_minutes int,start_date/due_date/test_date/review_date/release_date nullable strings,progress int,blocked_reason,blocked_until,require_file bool,fields JSON,created_by,created_at,updated_at,accepted_at nullable,actual_release_at nullable,milestone_id nullable)；TaskCollaborator(id,task_id,user_id)；WorkLog(id,task_id,user_id,work_date,minutes,note,created_at)；Delivery(id,task_id,version,summary,file_ids JSON,links JSON,test_evidence,worklog_ids JSON,created_by,created_at)；TaskEvent(id,task_id,actor_id,action,details JSON,created_at)；PlanVersion(id,task_id,version,start_date,due_date,reason,created_at)；File(id,task_id nullable,kind,filename,storage_key,sha256,size,content_type,shared bool,sensitive bool,created_by,created_at,text,parse_status,evidence JSON,ready bool)；FieldTemplate(id,name,type,fields JSON,version int)；Milestone(id,project_id,name,due_date)；Availability(id,user_id,start_date,end_date,reason)；AuditEvent(id,actor_id,action,details JSON,created_at)。各 ID string uuid，时间 ISO 字符串；JSON 默认 list/dict，不原地 mutate。

`services.py`: `TaskService(db: Session, actor: Principal)`，方法返回可 JSON 序列化 dict：`list_tasks(filters: dict = {}) -> list[dict]`；`get_task(task_id) -> dict`；`create_task(data: dict) -> dict`；`update_task(task_id, data: dict) -> dict`（data 必须 expected_version）；`action(task_id, action: str, data: dict) -> dict`，action 为 publish/start/progress/reassign/reschedule/cancel/submit/reject/accept/release；`log_work(task_id,data)`；`list_worklogs(task_id)`；`list_events(task_id)`；`recommend(data)`；`can_access(task: Task, write=False)`；`get_visible_projects()`；`file_access(file: File, write=False)`；`serialize(model) -> dict`。服务方法负责 commit 或回滚，不能被调用方外包长期事务。扩展和 MCP 不能绕过这些权限与状态用例。`save_upload(db, actor, upload, task_id, kind='output',shared=False,sensitive=False)` 在 files.py 异步提供。

## Web REST 响应

成功：直接对象或数组，无 data 外壳；错误 `{code,message,details,request_id}`。列表直接数组，后续 MCP 自己分页。所有管理更新使用 PATCH；所有日期 YYYY-MM-DD。首次种子两队三项目、admin@example.local/Admin123!、alice@example.local/Member123!、bob@example.local/Member123!。仅当 `TASK_CENTER_SEED_DEMO=1` 初始化样本；本地启动脚本显式设置。

- POST /api/v1/auth/login `{email,password}` → user + csrf_token，设置 Cookie。GET /auth/me → user。POST /auth/logout。
- GET /bootstrap → `{user,teams,projects,users,templates,milestones}`，所有数组已按权限过滤。
- GET/POST /users,/teams,/projects；PATCH /{collection}/{id}；POST /teams/{id}/members `{user_id,role}`、/projects/{id}/members `{user_id,role}`、/projects/{id}/teams `{team_id}`；GET/POST /availability；GET/POST/PATCH /templates；GET/POST /milestones。
- GET /tasks 支持 project_id,team_id,status,type,mine,q；POST /tasks body Task 字段；GET/PATCH /tasks/{id}；POST /tasks/{id}/{action} body expected_version + 操作字段；GET /tasks/{id}/events、/deliveries、/worklogs；POST /tasks/{id}/worklogs。
- POST /files multipart file,task_id 可空,kind(source/template/output),shared,sensitive → File；GET /files?task_id；GET /files/{id}/download；GET /files/{id}/text；PATCH /files/{id} `{shared,sensitive}`。
- POST /recommendations body project_id,skills[],estimated_minutes,due_date → 候选数组。

## 扩展模块 REST（独立 Agent 定义实现时保持这些路径）

- GET /reports/summary?start&end&team_id&project_id → `{totals,by_member,by_project,tasks}`；GET /reports/weekly?team_id&week_start → 快照或预览；POST /reports/weekly/generate `{team_id,week_start,recipients[]}`。
- GET /exports?format=xlsx|docx&task_id&start&end&team_id&project_id → 二进制下载。
- GET/POST /report-subscriptions；PATCH /report-subscriptions/{id}。
- GET/POST /mail-accounts；PATCH /mail-accounts/{id}；POST /mail-accounts/{id}/test；GET /notifications；POST /notifications/{id}/retry；POST /notifications/{id}/resolve `{sent:bool}`。
- GET /model-config；PUT /model-config；POST /model-config/test。
- GET/POST /conversations；GET /conversations/{id}（含 messages、drafts）；POST /conversations/{id}/messages `{content,file_ids[],provider?,model?}` → run_id；GET /conversations/{id}/runs/{run_id}/events SSE；POST /conversations/{id}/runs/{run_id}/stop；POST /conversations/{id}/runs/{run_id}/retry。
- PATCH /drafts/{id} body expected_version + patch；POST /drafts/publish `{task_ids:[],versions:{id:version}}` → 逐条结果。
- GET /operations/status；POST /operations/backup → backup manifest；GET /operations/backups。

## MCP 管理 REST（MCP Agent）

- GET/POST /agent-credentials；POST body `{name,user_id,project_ids,scopes,expires_in_days}` → 仅创建时返回 token；GET 返回脱敏；DELETE /agent-credentials/{id}。
- MCP create_mcp_app() 返回可 mount 于 /mcp 的 ASGI app，并提供 lifespan 集成说明；管理 router prefix /api/v1；上传 HTTP 入口复用 Bearer 身份及租约。

## Agent 工作规则

先写测试并运行失败，再实现；禁止改其他 Agent 所属文件或创建 Git 提交。需要共享接口变化发消息给主 Agent，自动判断，不问用户。测试解释配置缺失，禁止伪造真实 LLM/SMTP 成功。结束将实现、命令与结果写 .agent-tmp/implementation/<task>-report.md。不派生子 Agent。

## 终审后的报表与授权契约补充（2026-12-11）

- `GET /reports/weekly/export?team_id&week_start&format=docx|xlsx` 只下载既有固定周报快照；未生成时返回 `SNAPSHOT_NOT_FOUND`，不会以实时分析替代历史快照。
- 周报返回 `members` 数组，每项含 `user_id`、`name`、`accepted`、`blocked`、`carryover`、`next_week`（均为任务数组）及分钟统计。分类统一由服务端按北京时间完成；`by_member` 继续保留数值汇总。旧快照的分类仅从其已保存的数据补充，不读取后来变化的任务内容。
- 唯一全队周报快照须由组织管理员或拥有该团队全部项目管理范围的主管生成。窄范围用户可以预览已授权数据，但不能先占用全队周次快照。读取、导出及发送快照前复核当前任务、附件及字段授权，降权后拒绝旧快照。
- 项目汇总包含 `actual_minutes`，按实际工时发生日期和所属项目聚合，改派不改变原填报人的工时。其他成员工时的可见性按当前用户对该任务的管理授权判断，不以全局角色替代项目权限。
- 模型配置增加 `sensitive_grants: [{project_id, provider}]`。`allow_sensitive` 只是总开关；每轮外发须对当前会话项目、文件直接归属工单及全部 `TaskFile` 关联工单的原属项目逐一命中实际供应商的明确批准规则；首次未关联材料以当前会话项目为范围。只有管理员可维护该规则，默认没有批准。
- `secret_env`、`secret_file`、`oauth_client_secret_env` 为部署级邮箱凭证引用，仅组织管理员可设置或使用。普通主管提交个人加密授权，不能借用部署者密钥。发信出队时重新核对收件人项目及业务关系；改派旧负责人告知保留其独立语义，但仍要求有效项目授权。
- Word/Excel 任务及计划历史保留预计测试、验收、上线日期和交付要求；历史未记录的日期允许为空。
