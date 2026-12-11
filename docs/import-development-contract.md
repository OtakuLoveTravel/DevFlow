# 本轮并行实现契约

日期：2026-12-11。本轮临时分工：主Agent拥有models.py/services.py/main.py/migrations及新增workspace.py；身份Agent拥有api.py/core/security.py及identity.py；导入Agent拥有import_workbook.py/imports.py和自身测试；前端Agent拥有frontend/。不改其他Agent的文件，不Git提交、不派生子Agent。接口变更发主Agent决定，勿问用户。

## 共享模型（主Agent落盘）

- User.email 改nullable；新增username(String unique nullable，兼容旧测试fixtures)、must_change_password(Boolean default False)。导入username=原姓名，维护admin username=admin。临时密码只保存hash，单独受控bootstrap_credentials.json用于一次交付。
- Project.git_url(Text default '')。
- Customer(id,name unique,description default '')。
- ProjectCustomer(id,project_id FK,customer_id FK,git_branch default '',unique(project_id,customer_id))。
- UserWorkspace(id,user_id FK,project_id FK,customer_id FK nullable,customer_key String default '',local_directory Text,unique(user_id,project_id,customer_key))；customer_key=customer_id或空字符串，避免SQLite NULL唯一约束漏洞。
- ImportBatch(id,source_name,source_sha256 unique,source_url,source_storage_key,status,summary JSON,created_by FK users,created_at)。
- ImportRow(id,batch_id FK,row_number Integer,sheet_name,raw JSON,task_id FK tasks nullable,warnings JSON,unique(batch_id,sheet_name,row_number))。
- Task新增customer_id nullable FK、source_status Text default ''、source_batch_id nullable FK import_batches、source_row nullable int。
- EmailVerification新增target_email nullable String，兼容原有只验证当前邮箱。

## 新API

身份Agent：POST /auth/login 接受{identifier?,email?,password}，按username或已绑定email查；旧email字段兼容。新用户must_change_password时get_principal仅允许/auth/me、/auth/logout、/auth/password/change；其余428 PASSWORD_CHANGE_REQUIRED。POST /auth/password/change {current_password,new_password} 返回user并清除首次改密标志，吊销其余会话/Agent凭证。POST /auth/email/bind/request {email}，POST /auth/email/bind/confirm {token}；请求不能直接覆盖已有已验证邮箱；POST /users/{id}/reset-password 管理员返回一次temp_password+user。原验证接口继续兼容。

主Agentworkspace.router prefix=/api/v1：GET/POST /customers，PATCH /customers/{id}；GET/POST /projects/{id}/customers（POST {customer_id,git_branch?}）；PATCH /projects/{id}/customers/{customer_id} {git_branch}；GET /workspaces；PUT /workspaces {project_id,customer_id?,local_directory}；DELETE /workspaces/{id}。所有目录仅本人，管理员也不能读取别人路径。

身份Agent在既有项目create/patch白名单加入git_url，调用workspace.validate_git_url；现有bootstrap响应新增customers、project_customers；项目GET对象含customer_links。创建/编辑User支持username和email可选，不允许普通主管改身份。

TaskService.get_task 返回customer_name与execution_context {git_url,git_branch,local_directory,customer_id,customer_name,workspace_configured}（只当前主体目录；项目默认目录可被客户覆盖）。list_tasks、reports、exports、timeline按customer_id过滤。Task create/update允许customer_id，但必须在ProjectCustomer关系内。paused状态需经理pause/resume（保留原状态，不当取消）。来源只读字段不可普通patch。

导入Agentimports.router prefix=/api/v1：GET /imports；POST /imports/preview multipart file（只admin，保存受控源工作簿，返回ImportBatch含summary）；GET /imports/{id} 返回summary与可核对行分页（limit<=100）；POST /imports/{id}/apply 幂等新增导入（只admin，不在Web暴露无保护清空功能）；GET /imports/{id}/credentials 管理员一次性初始账号清单（可仅返回已生成未取用的临时清单，别持久明文到DB）；GET /imports/{id}/source 原始xlsx下载只admin。stage reset由主Agent离线备份/切换执行。

## 导入公共函数

`parse_workbook(path: Path) -> dict` 返回 `{source_name,source_sha256,sheet_name,headers,records,summary}`；record至少含row_number、raw（日期ISO、所有22列+hyperlink元数据）、normalized、images列表。图片bytes不进raw JSON，使用zip_media路径或独立缓存。summary至少有效/空白行、项目客户人员去重、原状态计数、图片/链接/警告。

`apply_workbook(db: Session, actor: Principal, parsed: dict, data_dir: Path, *, batch_id: str|None=None) -> dict` 负责事务与幂等；支持db.info['defer_commit']=True仅flush。创建默认Team成都研发部、所有项目/客户关系、原表实际参与人项目授权、Task/Collaborator/Plan/Delivery（仅真实存在的历史证据）/Event/ImportRow与批次。保留maintenance admin actor，不自行删旧库。返回 `{batch_id,summary,created_task_ids,credentials:[{username,name,temp_password}],...}`。stage新库中同函数导入后主Agent切换。

原来源行843任务，不合并同标题；原行845空业务内容归档不建任务。保留原状态、6种日期、开发多人员、测试、签字、超链接104个和DISPIMG引用图片21处。原文件21份图片整体保留（另一个media条目为目录），不把公式当执行指令。人天*480为预计分钟，不乘人力，不造实际WorkLog。未区分需求BUG的原表默认requirement并留原字段。历史缺验收标准/交付物留空，不调用publish补造；已结束记录无真实日期时accepted_at保持None且留警告。

## 约束和验证

只读源在.agent-tmp/kdocs-import/source.xlsx（源原文件根目录已忽略）。不读取.env内容到报告，不发真实邮件，不调用LLM处理真实表。先写失败测试，跑通过后报告.agent-tmp/kdocs-import/<task>-report.md。原131测试应兼容；需要改变既有语义的地方明确补回归并告知主Agent。
