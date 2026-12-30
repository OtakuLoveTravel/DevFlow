# 前端功能与插件操作对照

本表对应当前源码。插件入口以服务器向当前连接公布的工具为准。

## 连接一次

在「插件与设备」选择客户端。本人核对配对码后，勾选「按本人账号使用平台」。也可以在「系统设置 → 订阅凭证」为本人新建同类独立凭证。只读成员通过配对连接。授权写在真实令牌对应的账号上，不能用 `user_id` 切换调用者。用户维护、改派等参数中的成员编号仅指定操作对象。

- 原来的项目凭证、后台任务订阅和 OAuth 凭证保持各自的授权范围。平台授权 `platform:account` 不能挂到别人的账号，也不能用改任务权限的方式增加。给插件操作整个平台时，所有当前和以后获得的本人权限都在范围内，包括管理员的管理权限。
- 查询和写入都会核对账号、凭证、角色和具体对象。取消成员关系、停用账号、撤销令牌后，以最新权限为准。已生效的业务变更不会因撤销令牌自动回滚。
- 接入地址为本服务的 `/mcp`。客户端自行持有 Bearer 密钥，不要把密钥粘贴进对话。密码、验证码和一次性凭据只在本人网页登录后填写或读取。

## 怎么用

| 想做的事 | 工具 | 参数示例 |
| --- | --- | --- |
| 查看当前账号、页面和功能分组 | `platform_catalog` | `{}` |
| 按网页入口找操作 | `platform_catalog` | `{"page":"/mine","keyword":"测试工单"}` |
| 按模块找操作 | `platform_catalog` | `{"module":"deployments"}` |
| 查看参数 | `platform_catalog` | `{"action":"tasks.dispatch_test"}` |
| 找可由本人认领的工作 | `platform_query` | `{"action":"tasks.list","query":{"mine_view":"claimable"}}` |
| 明确要发布给自己做并自行验收 | `platform_execute` | `{"action":"tasks.add_todo","body":{"project_id":"项目编号","title":"核对账单"},"request_id":"todo-001"}` |
| 补录本人已完成的独立工作 | `platform_execute` | `{"action":"tasks.record_completed","body":{"project_id":"项目编号","title":"修复清单导出"},"request_id":"log-001"}` |
| 本人已完成原单并送验 | `platform_execute` | `{"action":"tasks.submit_own","ids":{"ident":"任务编号"},"body":{"expected_version":3,"summary":"核对导出列与筛选结果一致"},"request_id":"submit-001"}` |
| 查看我本周完成的任务 | `platform_query` | `{"action":"tasks.list","query":{"mine_view":"completed","period":"week","sort_by":"completed_at"}}` |
| 核对本人能看到的请休假 | `platform_query` | `{"action":"leave.list"}` |
| 从已验收任务派发测试工单 | `platform_execute` | `{"action":"tasks.dispatch_test","ids":{"ident":"原任务编号"},"body":{"expected_version":3},"request_id":"qa-001"}` |
| 核对这次写入 | `platform_receipt` | `{"request_id":"qa-001"}` |

宿主支持卡片时，可用 `platform_catalog` 查看本人网页入口、待处理任务和已完成任务。卡片只读，点击入口在 DevFlow 网页继续。只支持文本的客户端可直接使用上述工具。

上面的编号和版本仅为示例。先查询对象，使用返回的内部 `id` 和实际 `version`。每个新操作用新的 `request_id`，重试同一操作沿用原编号。回执只返回状态，不重放业务正文。遇到 `unknown` 时先查询实际业务状态。同一编号不能用于不同内容。

- `page` 使用目录返回的页面路径。目录按页面归集相关业务模块，也会返回该页链接，便于回到网页操作。目录按账号角色过滤，具体对象的可用操作还取决于成员关系、状态和版本。
- 目录里的 `ids` 是路径对象，`query` 是查询参数，`body` 是表单。文件上传传 `file.name` 和 `file.base64`，下载从 `byte_offset=0` 开始，按返回的 `next_byte_offset` 继续，直到为空。列表支持 `offset` 和 `limit`。
- 普通业务按表中工具调用。标记「本人」的操作先返回十分钟有效的确认链接，必须由发起授权的本人登录核对。可选的 `private_fields` 只传需要本人输入的字段名，服务端不向插件返回密钥。「原页」由已有的设备、工作台或第三方授权页面完成，结果到对应业务模块核实。工具不能替本人批准自己的授权。
- 任务列表可用 `mine_view` 选待处理、全部、已完成或可认领，用 `quick` 选待认领、逾期或受阻等条件。选择 `date_field` 后可用 `period` 或自填 `start`、`end`。筛选与排序在分页前完成。自动执行仍须走任务授权、领取、租约和送验流程，详见 [MCP 契约](mcp-contract.md)。
- [本人办理](personal-workflow.md)时，补录、认领开工、直接送验只需外层 `request_id`。`pending` 代表等待本人在网页核对，并未写入任务。每个新操作使用不同编号，同一请求重试沿用原编号。转运维还须本人确认 `test_passed=true`，仅生成工单。
- 本表按业务操作对照。网页的缩放、抽屉、复制、主题和动画回放等本地交互没有独立服务器接口。插件读取相同业务数据，相关显示和本机操作由客户端完成。安装软件、登录、第三方授权和私密输入保留本人参与。接入方使用的回调、握手与健康检查不作为业务操作开放。

## 对照范围

本版覆盖 229 个已登录的业务接口，共 297 项操作。同一路由中的任务动作、收件箱按钮、设备控制和流程指令分开列出。路径里的花括号是需要提供的对象编号，动态动作名由服务端固定。权限以原业务服务校验为准。

[目录和动态动作核对测试](../backend/tests/test_platform_catalog.py)会在新增业务接口或指令缺少映射时报告差异。

## 工作总览、今日计划与收件箱

入口 `/`、`/feature-02`、`/feature-03`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 工作台初始化和当前授权 | `workspace.bootstrap` | 查询 | `GET /api/v1/bootstrap` |
| 今日计划 | `today.plan` | 查询 | `GET /api/v1/today/plan` |
| 导出今日计划 | `today.export` | 查询 | `GET /api/v1/today/export` |
| 快速记录 | `today.capture` | 执行 | `POST /api/v1/today/capture` |
| 保存个人笔记 | `today.note` | 执行 | `POST /api/v1/today/note` |
| 更新个人计划偏好 | `today.preferences` | 执行 | `POST /api/v1/today/preferences` |
| 快速建单选项 | `today.options` | 查询 | `GET /api/v1/today/options/{project_id}` |
| 从记录批量建单 | `today.drafts` | 执行 | `POST /api/v1/today/drafts` |
| 快速回复任务 | `today.reply` | 执行 | `POST /api/v1/today/reply/{task_id}` |
| 排查重复任务 | `today.duplicates` | 执行 | `POST /api/v1/today/duplicates` |
| 从输入整理待办 | `today.suggest` | 执行 | `POST /api/v1/today/suggest` |
| 我的任务通知 | `inbox.list` | 查询 | `GET /api/v1/feature-03/notifications` |
| 规则运行记录 | `inbox.events` | 查询 | `GET /api/v1/feature-03/events` |
| 通知偏好 | `inbox.preferences` | 查询 | `GET /api/v1/feature-03/preferences` |
| 保存通知偏好 | `inbox.save_preferences` | 执行 | `PUT /api/v1/feature-03/preferences` |
| 自动化规则 | `rules.list` | 查询 | `GET /api/v1/feature-03/rules` |
| 预览自动化规则 | `rules.preview` | 执行 | `POST /api/v1/feature-03/preview` |
| 新建或修改规则 | `rules.save` | 执行 | `POST /api/v1/feature-03/rules` |
| 启用或停用规则 | `rules.toggle` | 执行 | `POST /api/v1/feature-03/rules/{ident}` |
| 核对发送结果 | `rules.verify` | 执行 | `POST /api/v1/feature-03/runs/{ident}` |
| 工作总览和报告分析 | `dashboard.analysis` | 执行 | `POST /api/v1/dashboard/analysis` |
| 组织协作信号 | `dashboard.signals` | 查询 | `GET /api/v1/dashboard/organization-signals` |
| 标记已读 | `inbox.read` | 执行 | `POST /api/v1/feature-03/notifications` · `read` |
| 稍后提醒 | `inbox.later` | 执行 | `POST /api/v1/feature-03/notifications` · `later` |
| 恢复通知 | `inbox.restore` | 执行 | `POST /api/v1/feature-03/notifications` · `restore` |
| 标记打开 | `inbox.open` | 执行 | `POST /api/v1/feature-03/notifications` · `open` |

## 任务中心、我的任务和派测

入口 `/tasks`、`/mine`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 字段模板列表 | `templates.list` | 查询 | `GET /api/v1/templates` |
| 新建字段模板 | `templates.create` | 执行 | `POST /api/v1/templates` |
| 修改字段模板 | `templates.update` | 执行 | `PATCH /api/v1/templates/{ident}` |
| 项目里程碑 | `milestones.list` | 查询 | `GET /api/v1/milestones` |
| 新建里程碑 | `milestones.create` | 执行 | `POST /api/v1/milestones` |
| 任务中心和我的任务，按项目、团队、成员、状态、类型、关键日期或关键词筛选 | `tasks.list` | 查询 | `GET /api/v1/tasks` |
| 创建任务、需求、开发任务、缺陷、工单、文件任务或关联草稿 | `tasks.create` | 执行 | `POST /api/v1/tasks` |
| 发布到我的待办，由本人执行和验收，不授权 AI 执行 | `tasks.add_todo` | 执行 · 本人 | `POST /api/v1/tasks/add-todo` |
| 补录本人已完成的独立工作，完成日期默认今天，不代验收 | `tasks.record_completed` | 执行 · 本人 | `POST /api/v1/tasks/record-completed` |
| 我来做，认领并开始未分配任务，无需授权 AI 执行 | `tasks.claim_start` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/claim-start` |
| 我已做完，直接提交本人交付结果并送验，无需授权 AI 执行 | `tasks.submit_own` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/submit-own` |
| 任务回收站 | `tasks.recycle_bin` | 查询 | `GET /api/v1/tasks/recycled-drafts` |
| 批量删除或恢复草稿 | `tasks.batch_drafts` | 执行 | `POST /api/v1/tasks/batch-drafts` |
| 批量发布草稿 | `tasks.batch_publish` | 执行 | `POST /api/v1/tasks/batch-publish` |
| 任务详情、关联任务和本人可执行操作 | `tasks.get` | 查询 | `GET /api/v1/tasks/{ident}` |
| 编辑任务及关联、附件、执行人和验收要求 | `tasks.update` | 执行 | `PATCH /api/v1/tasks/{ident}` |
| 查看活动记录 | `tasks.events` | 查询 | `GET /api/v1/tasks/{ident}/events` |
| 查看计划变更 | `tasks.plans` | 查询 | `GET /api/v1/tasks/{ident}/plans` |
| 查看交付版本和验收记录 | `tasks.deliveries` | 查询 | `GET /api/v1/tasks/{ident}/deliveries` |
| 从已完成任务一键派发测试工单，可指定测试人和截止日期 | `tasks.dispatch_test` | 执行 | `POST /api/v1/tasks/{ident}/dispatch-test` |
| 将已验收需求转为开发任务，可指定执行人和截止日期 | `tasks.dispatch_development` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/dispatch-development` |
| 本人确认本轮测试通过后转运维，仅生成工单 | `tasks.dispatch_operations` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/dispatch-operations` |
| 推荐执行人及假期冲突 | `tasks.recommend` | 执行 | `POST /api/v1/recommendations` |
| 任务邮件状态 | `tasks.notifications` | 查询 | `GET /api/v1/tasks/{task_id}/dispatch` |
| 确认或取消智能体执行 | `tasks.set_ai_execution` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/set_ai_execution` |
| 删除本人任务 | `tasks.discard_task` | 执行 | `POST /api/v1/tasks/{ident}/discard_task` |
| 恢复已删除任务 | `tasks.restore_task` | 执行 | `POST /api/v1/tasks/{ident}/restore_task` |
| 删除草稿 | `tasks.discard_draft` | 执行 | `POST /api/v1/tasks/{ident}/discard_draft` |
| 恢复草稿 | `tasks.restore_draft` | 执行 | `POST /api/v1/tasks/{ident}/restore_draft` |
| 修改执行方式 | `tasks.set_execution_mode` | 执行 | `POST /api/v1/tasks/{ident}/set_execution_mode` |
| 设置任务负责人 | `tasks.set_owners` | 执行 | `POST /api/v1/tasks/{ident}/set_owners` |
| 认领任务 | `tasks.claim` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/claim` |
| 发布任务 | `tasks.publish` | 执行 | `POST /api/v1/tasks/{ident}/publish` |
| 暂停任务 | `tasks.pause` | 执行 | `POST /api/v1/tasks/{ident}/pause` |
| 继续任务 | `tasks.resume` | 执行 | `POST /api/v1/tasks/{ident}/resume` |
| 开始任务 | `tasks.start` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/start` |
| 更新进度或受阻信息 | `tasks.progress` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/progress` |
| 改派任务 | `tasks.reassign` | 执行 | `POST /api/v1/tasks/{ident}/reassign` |
| 调整计划 | `tasks.reschedule` | 执行 | `POST /api/v1/tasks/{ident}/reschedule` |
| 终止任务 | `tasks.cancel` | 执行 | `POST /api/v1/tasks/{ident}/cancel` |
| 提交交付并送验 | `tasks.submit` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/submit` |
| 验收后退回 | `tasks.return_accepted` | 执行 · 本人 | `POST /api/v1/tasks/{ident}/return_accepted` |
| 验收通过 | `tasks.accept` | 执行 | `POST /api/v1/tasks/{ident}/accept` |
| 验收退回 | `tasks.reject` | 执行 | `POST /api/v1/tasks/{ident}/reject` |
| 登记实际测试 | `tasks.record_test` | 执行 | `POST /api/v1/tasks/{ident}/record_test` |
| 登记上线 | `tasks.release` | 执行 | `POST /api/v1/tasks/{ident}/release` |

## 日历、排期与团队休假

入口 `/timeline`、`/leave`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 团队请假和休假 | `leave.list` | 查询 | `GET /api/v1/availability` |
| 登记请假或休假 | `leave.create` | 执行 | `POST /api/v1/availability` |
| 可代为维护假期的员工 | `leave.members` | 查询 | `GET /api/v1/availability/members` |
| 修改请假或休假 | `leave.update` | 执行 | `PATCH /api/v1/availability/{ident}` |
| 撤销假期记录 | `leave.delete` | 执行 | `DELETE /api/v1/availability/{ident}` |
| 日历、看板和排期冲突 | `schedule.board` | 查询 | `GET /api/v1/feature-03/schedule` |
| 批量移动排期 | `schedule.shift` | 执行 | `POST /api/v1/feature-03/schedule` |

## 人员、团队、项目和离职交接

入口 `/organization`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 设置初始邮箱 | `users.initial_email` | 执行 | `POST /api/v1/users/{ident}/initial-email` |
| 重置成员密码 | `users.reset_password` | 执行 · 本人 | `POST /api/v1/users/{ident}/reset-password` |
| 成员档案 | `users.list` | 查询 | `GET /api/v1/users` |
| 新建用户 | `users.create` | 执行 | `POST /api/v1/users` |
| 修改成员档案、登录状态、可接任务和角色 | `users.update` | 执行 | `PATCH /api/v1/users/{ident}` |
| 可用发信账号 | `organization.mail_senders` | 查询 | `GET /api/v1/organization/mail-senders` |
| 团队和成员 | `teams.list` | 查询 | `GET /api/v1/teams` |
| 新建团队 | `teams.create` | 执行 | `POST /api/v1/teams` |
| 修改团队名称和发信账号 | `teams.update` | 执行 | `PATCH /api/v1/teams/{ident}` |
| 批量维护团队成员及角色 | `teams.replace_members` | 执行 | `PUT /api/v1/teams/{ident}/members` |
| 添加团队成员 | `teams.add_member` | 执行 | `POST /api/v1/teams/{ident}/members` |
| 移除团队成员 | `teams.remove_member` | 执行 | `DELETE /api/v1/teams/{ident}/members/{user_id}` |
| 项目列表及授权 | `projects.list` | 查询 | `GET /api/v1/projects` |
| 新建项目 | `projects.create` | 执行 | `POST /api/v1/projects` |
| 创建首个项目，选择已有团队或同时创建同名团队 | `projects.first` | 执行 · 本人 · 管理员 | `POST /api/v1/projects/first` |
| 查看项目进度 | `projects.progress` | 查询 | `GET /api/v1/projects/{ident}/progress` |
| 修改项目、负责人、仓库地址或暂停状态 | `projects.update` | 执行 | `PATCH /api/v1/projects/{ident}` |
| 批量维护项目成员及角色 | `projects.replace_members` | 执行 | `PUT /api/v1/projects/{ident}/members` |
| 添加项目成员 | `projects.add_member` | 执行 | `POST /api/v1/projects/{ident}/members` |
| 移除项目成员 | `projects.remove_member` | 执行 | `DELETE /api/v1/projects/{ident}/members/{user_id}` |
| 授权团队加入项目 | `projects.authorize_team` | 执行 | `POST /api/v1/projects/{ident}/teams` |
| 预览成员离职或交接影响 | `offboarding.preview` | 查询 | `GET /api/v1/offboarding/{user_id}` |
| 确认离职或交接 | `offboarding.confirm` | 执行 | `POST /api/v1/offboarding/{user_id}/confirm` |
| 预览角色调整影响 | `offboarding.permissions` | 查询 | `GET /api/v1/offboarding/{user_id}/permissions/{role}` |

## 客户、Git 分支与本机目录

入口 `/customers`、`/branches`、`/settings`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 预览GitHub议题或合并请求 | `git.github_preview` | 执行 | `POST /api/v1/github-references/preview` |
| 客户档案 | `customers.list` | 查询 | `GET /api/v1/customers` |
| 新建客户 | `customers.create` | 执行 | `POST /api/v1/customers` |
| 修改客户档案 | `customers.update` | 执行 | `PATCH /api/v1/customers/{ident}` |
| 项目客户关联 | `customers.projects` | 查询 | `GET /api/v1/projects/{project_id}/customers` |
| 关联项目与客户 | `customers.link` | 执行 | `POST /api/v1/projects/{project_id}/customers` |
| 修改客户分支 | `git.branch` | 执行 | `PATCH /api/v1/projects/{project_id}/customers/{customer_id}` |
| 本地工作目录 | `workspaces.list` | 查询 | `GET /api/v1/workspaces` |
| 保存项目工作目录 | `workspaces.save` | 执行 | `PUT /api/v1/workspaces` |
| 移除工作目录配置 | `workspaces.delete` | 执行 | `DELETE /api/v1/workspaces/{ident}` |
| 查看工作目录状态 | `workspaces.status` | 查询 | `GET /api/v1/workspaces/status` |
| 批量配置工作目录 | `workspaces.batch` | 执行 | `PUT /api/v1/workspaces/batch` |

## 实施管理与导入

入口 `/deployments`、`/settings`

例如询问「查看我参与的甲项目给乙客户部署的组件和状态」。按本人账号查询时，`deployments.list` 可同时筛选 `project_id` 和 `customer_id`。`deployments.get` 和 `deployments.components` 使用[同一套项目和客户权限](project-workflow.md#按项目和客户查看实施档案)。项目成员可读摘要，参与项目不授予修改、查看密码或原件的权限。只授权项目工作区的插件仍通过 `get_workspace_section` 查看实施状态。客户端无法展示卡片时，可从网页「实施管理」筛选项目和客户。

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 实施管理列表 | `deployments.list` | 查询 | `GET /api/v1/deployments` |
| 新建实施记录 | `deployments.create` | 执行 | `POST /api/v1/deployments` |
| 实施详情 | `deployments.get` | 查询 | `GET /api/v1/deployments/{ident}` |
| 更新实施进度、部署人员与配置 | `deployments.update` | 执行 | `PATCH /api/v1/deployments/{ident}` |
| 本人验证后查看服务器密码 | `deployments.reveal` | 执行 · 本人 | `POST /api/v1/deployments/{ident}/reveal` |
| 项目客户的实施组件 | `deployments.components` | 查询 | `GET /api/v1/project-customers/{project_customer_id}/implementations` |
| 新增项目客户实施组件 | `deployments.add_component` | 执行 | `POST /api/v1/project-customers/{project_customer_id}/implementations` |
| 导入历史 | `imports.list` | 查询 | `GET /api/v1/imports` |
| 上传并预览台账 | `imports.preview` | 执行 | `POST /api/v1/imports/preview` |
| 导入批次详情 | `imports.get` | 查询 | `GET /api/v1/imports/{batch_id}` |
| 确认导入 | `imports.apply` | 执行 | `POST /api/v1/imports/{batch_id}/apply` |
| 本人领取一次性初始账号清单 | `imports.credentials` | 执行 · 本人 | `GET /api/v1/imports/{batch_id}/credentials` |
| 下载台账原件 | `imports.source` | 查询 | `GET /api/v1/imports/{batch_id}/source` |

## 工作报告、代码活动、导出

入口 `/reports`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 任务汇总、筛选与统计 | `reports.summary` | 查询 | `GET /api/v1/reports/summary` |
| 查看团队周报 | `reports.weekly` | 查询 | `GET /api/v1/reports/weekly` |
| 团队周报历史 | `reports.weekly_history` | 查询 | `GET /api/v1/reports/weekly/history` |
| 生成团队周报 | `reports.generate_weekly` | 执行 | `POST /api/v1/reports/weekly/generate` |
| 导出团队周报 | `reports.export_weekly` | 查询 | `GET /api/v1/reports/weekly/export` |
| 导出任务、需求或交付 | `exports.download` | 查询 | `GET /api/v1/exports` |
| 新建导出作业 | `exports.create` | 执行 | `POST /api/v1/exports/jobs` |
| 导出作业列表 | `exports.list` | 查询 | `GET /api/v1/exports/jobs` |
| 下载导出作业文件 | `exports.file` | 查询 | `GET /api/v1/exports/jobs/{job_id}/download` |
| 查看个人周报 | `reports.personal` | 查询 | `GET /api/v1/reports/personal` |
| 生成个人周报 | `reports.generate_personal` | 执行 | `POST /api/v1/reports/personal/generate` |
| 导出个人周报 | `reports.export_personal` | 查询 | `GET /api/v1/reports/personal/export` |
| 个人周报历史 | `reports.personal_history` | 查询 | `GET /api/v1/reports/personal/history` |
| 查看日报 | `reports.daily` | 查询 | `GET /api/v1/reports/daily` |
| 生成日报 | `reports.generate_daily` | 执行 | `POST /api/v1/reports/daily/generate` |
| 保存日报 | `reports.save_daily` | 执行 | `POST /api/v1/reports/daily/autosave` |
| 日报历史 | `reports.daily_history` | 查询 | `GET /api/v1/reports/daily/history` |
| 查看阶段报告 | `reports.stage` | 查询 | `GET /api/v1/reports/stage` |
| 生成阶段报告 | `reports.generate_stage` | 执行 | `POST /api/v1/reports/stage/generate` |
| 保存阶段报告 | `reports.save_stage` | 执行 | `POST /api/v1/reports/stage/autosave` |
| 阶段报告历史 | `reports.stage_history` | 查询 | `GET /api/v1/reports/stage/history` |
| 导出阶段报告 | `reports.export_stage` | 查询 | `GET /api/v1/reports/stage/export` |
| 活动统计项目列表 | `activity.projects` | 查询 | `GET /api/v1/feature-04/projects` |
| 配置代码活动来源 | `activity.source` | 执行 · 本人 | `POST /api/v1/feature-04/{project}/source` |
| 登记代码活动 | `activity.add` | 执行 | `POST /api/v1/feature-04/{project}/activity` |
| 代码活动明细 | `activity.list` | 查询 | `GET /api/v1/feature-04/{project}/activity` |
| 更正活动关联任务 | `activity.link` | 执行 | `POST /api/v1/feature-04/{project}/activity/{key}` |
| 查看项目风险 | `activity.risks` | 查询 | `GET /api/v1/feature-04/{project}/risks` |
| 修改项目风险规则 | `activity.rules` | 执行 | `POST /api/v1/feature-04/{project}/rules` |
| 交付活跃度报告 | `activity.report` | 查询 | `GET /api/v1/feature-04/{project}/report` |
| 保存阶段简报 | `activity.save_brief` | 执行 | `POST /api/v1/feature-04/{project}/briefs` |
| 历史简报 | `activity.briefs` | 查询 | `GET /api/v1/feature-04/{project}/briefs` |
| 简报详情 | `activity.brief` | 查询 | `GET /api/v1/feature-04/{project}/briefs/{key}` |
| 下载简报 | `activity.download` | 查询 | `GET /api/v1/feature-04/{project}/download` |

## 附件与文档

入口 `/documents`、`/tasks`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 上传附件、模板、来源或产出 | `files.upload` | 执行 | `POST /api/v1/files` |
| 文档管理 | `documents.list` | 查询 | `GET /api/v1/documents` |
| 任务文件 | `files.list` | 查询 | `GET /api/v1/files` |
| 下载文件 | `files.download` | 查询 | `GET /api/v1/files/{ident}/download` |
| 读取文件文本 | `files.text` | 查询 | `GET /api/v1/files/{ident}/text` |
| 修改文件和分享设置 | `files.update` | 执行 | `PATCH /api/v1/files/{ident}` |
| 预览附件、页签和分页 | `files.preview` | 查询 | `GET /api/v1/files/{ident}/preview` |
| 读取预览内容 | `files.preview_content` | 查询 | `GET /api/v1/files/{ident}/preview/content` |

## 虚拟办公室、执行进度与接力

入口 `/office`、`/feature-05`

用 `office.floor` 查可见工位和队列，进一步核对某次执行时使用 `office.node`。网页的[交接回放](office-floor.md#交接与回放)只重建历史视图。人物动画、天气与光照由网页绘制，不影响插件查询范围。

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 个人任务工作台 | `workbench.tasks` | 查询 | `GET /api/v1/workbench` |
| 查看待确认操作 | `workbench.intent` | 查询 | `GET /api/v1/workbench/intents/{ident}` |
| 查看自动接力交付 | `workbench.relay_review` | 查询 | `GET /api/v1/workbench/relays/{relay_id}/review` |
| 确认或拒绝本人委托 | `workbench.confirm` | 执行 · 原页 | `POST /api/v1/workbench/intents/{ident}/confirm` |
| 确认接力送验 | `workbench.confirm_review` | 执行 · 原页 | `POST /api/v1/workbench/relays/{relay_id}/review/confirm` |
| 自动接力列表 | `workbench.relays` | 查询 | `GET /api/v1/workbench/relays` |
| 撤销自动接力 | `workbench.revoke_relay` | 执行 | `POST /api/v1/workbench/relays/{ident}/revoke` |
| 本人确认批量发布 | `workbench.confirm_batch` | 执行 · 原页 | `POST /devflow-batch-publish/{ident}` |
| 虚拟办公室、工位、队列和交接记录 | `office.floor` | 查询 | `GET /api/v1/team-flow` |
| 查询办公室城市、时间和天气 | `office.environment` | 查询 | `GET /api/v1/office/environment` |
| 协作节点活动 | `office.node` | 查询 | `GET /api/v1/team-flow/{project_id}/{run_id}/{node_id}` |
| 执行进度和设备概览 | `execution.overview` | 查询 | `GET /api/v1/execution` |
| 查看执行进度、流程与接力 | `execution.get` | 查询 | `GET /api/v1/execution/{task_id}` |
| 恢复演练 | `recovery.list` | 查询 | `GET /api/v1/operations/recovery` |
| 发起恢复演练 | `recovery.create` | 执行 | `POST /api/v1/operations/recovery` |
| 预览恢复演练结果 | `recovery.preview` | 执行 | `POST /api/v1/operations/recovery/{ident}/preview` |
| 推荐流程 | `execution.suggest_flow` | 执行 | `POST /api/v1/execution/{task_id}` · `suggest_flow` |
| 启动执行流程 | `execution.instantiate` | 执行 | `POST /api/v1/execution/{task_id}` · `instantiate` |
| 推进流程 | `execution.advance` | 执行 | `POST /api/v1/execution/{task_id}` · `advance` |
| 请求设备执行 | `execution.dispatch` | 执行 | `POST /api/v1/execution/{task_id}` · `dispatch` |
| 撤销设备执行 | `execution.cancel_run` | 执行 | `POST /api/v1/execution/{task_id}` · `cancel_run` |
| 暂停执行 | `execution.pause` | 执行 | `POST /api/v1/execution/{task_id}` · `pause` |
| 继续执行 | `execution.resume` | 执行 | `POST /api/v1/execution/{task_id}` · `resume` |
| 改派执行人 | `execution.reassign` | 执行 | `POST /api/v1/execution/{task_id}` · `reassign` |
| 退回执行 | `execution.reject` | 执行 | `POST /api/v1/execution/{task_id}` · `reject` |
| 验收后退回 | `execution.return_accepted` | 执行 · 本人 | `POST /api/v1/execution/{task_id}` · `return_accepted` |
| 停止设备执行 | `execution.stop` | 执行 | `POST /api/v1/execution/{task_id}` · `stop` |
| 提醒进度 | `execution.remind` | 执行 | `POST /api/v1/execution/{task_id}` · `remind` |
| 补充材料 | `execution.materials` | 执行 | `POST /api/v1/execution/{task_id}` · `materials` |
| 接管执行 | `execution.takeover` | 执行 | `POST /api/v1/execution/{task_id}` · `takeover` |
| 重试执行 | `execution.retry` | 执行 | `POST /api/v1/execution/{task_id}` · `retry` |
| 恢复执行 | `execution.recover` | 执行 | `POST /api/v1/execution/{task_id}` · `recover` |
| 中止交接 | `execution.abort_handoff` | 执行 | `POST /api/v1/execution/{task_id}` · `abort_handoff` |
| 终止执行 | `execution.cancel` | 执行 | `POST /api/v1/execution/{task_id}` · `cancel` |
| 核对停止状态 | `execution.verify_stop` | 执行 | `POST /api/v1/execution/{task_id}` · `verify_stop` |
| 流程节点重试 | `execution.flow_retry` | 执行 | `POST /api/v1/execution/{task_id}` · `flow_retry` |
| 流程节点退回 | `execution.flow_return` | 执行 | `POST /api/v1/execution/{task_id}` · `flow_return` |
| 流程节点重置 | `execution.flow_reset` | 执行 | `POST /api/v1/execution/{task_id}` · `flow_reset` |

## 任务助手、材料、知识与流程

入口 `/assistant`、`/feature-06`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 对话列表 | `assistant.conversations` | 查询 | `GET /api/v1/conversations` |
| 新建对话 | `assistant.create` | 执行 | `POST /api/v1/conversations` |
| 选择项目、客户和主责团队 | `assistant.context` | 执行 | `PATCH /api/v1/conversations/{conversation_id}/context` |
| 对话详情和草稿 | `assistant.get` | 查询 | `GET /api/v1/conversations/{conversation_id}` |
| 发送消息 | `assistant.send` | 执行 | `POST /api/v1/conversations/{conversation_id}/messages` |
| 增量读取回复和生成状态 | `assistant.events` | 查询 | `GET /api/v1/conversations/{conversation_id}/runs/{run_id}/events` |
| 停止生成 | `assistant.stop` | 执行 | `POST /api/v1/conversations/{conversation_id}/runs/{run_id}/stop` |
| 重试生成 | `assistant.retry` | 执行 | `POST /api/v1/conversations/{conversation_id}/runs/{run_id}/retry` |
| 编辑对话草稿 | `assistant.edit_draft` | 执行 | `PATCH /api/v1/drafts/{draft_id}` |
| 确认对话草稿 | `assistant.confirm_drafts` | 执行 | `POST /api/v1/drafts/confirm` |
| 发布对话草稿 | `assistant.publish` | 执行 | `POST /api/v1/drafts/publish` |
| 批量建单项目 | `materials.projects` | 查询 | `GET /api/v1/feature-06` |
| 识别语音 | `materials.audio` | 执行 | `POST /api/v1/feature-06/recognize/audio` |
| 建单项目选项 | `materials.options` | 执行 | `POST /api/v1/feature-06/options` |
| 识别截图 | `materials.recognize_screenshot` | 执行 | `POST /api/v1/feature-06/recognize_screenshot` |
| 批次详情 | `materials.batch_details` | 执行 | `POST /api/v1/feature-06/batch_details` |
| 保存材料策略 | `materials.save_material_policy` | 执行 | `POST /api/v1/feature-06/save_material_policy` |
| 设置原文分享 | `materials.set_material_sharing` | 执行 | `POST /api/v1/feature-06/set_material_sharing` |
| 整理建单材料 | `materials.extract_material` | 执行 | `POST /api/v1/feature-06/extract_material` |
| 从材料创建任务草稿 | `materials.create_material_drafts` | 执行 | `POST /api/v1/feature-06/create_material_drafts` |
| 检索相似任务 | `materials.search_similar_tasks` | 执行 | `POST /api/v1/feature-06/search_similar_tasks` |
| 检索知识 | `materials.search_knowledge` | 执行 | `POST /api/v1/feature-06/search_knowledge` |
| 导出知识 | `materials.export_knowledge` | 执行 | `POST /api/v1/feature-06/export_knowledge` |
| 预览知识条目 | `materials.prepare_knowledge` | 执行 | `POST /api/v1/feature-06/prepare_knowledge` |
| 知识待审列表 | `materials.knowledge_inbox` | 执行 | `POST /api/v1/feature-06/knowledge_inbox` |
| 保存知识草稿 | `materials.save_knowledge_draft` | 执行 | `POST /api/v1/feature-06/save_knowledge_draft` |
| 审核知识 | `materials.review_knowledge` | 执行 | `POST /api/v1/feature-06/review_knowledge` |
| 反馈知识使用效果 | `materials.knowledge_feedback` | 执行 | `POST /api/v1/feature-06/knowledge_feedback` |
| 查看协作流程 | `materials.list_flows` | 执行 | `POST /api/v1/feature-06/list_flows` |
| 模拟流程 | `materials.simulate_flow` | 执行 | `POST /api/v1/feature-06/simulate_flow` |
| 保存流程 | `materials.save_flow` | 执行 | `POST /api/v1/feature-06/save_flow` |
| 发现流程模板 | `materials.list_flow_templates` | 执行 | `POST /api/v1/feature-06/list_flow_templates` |
| 预览流程模板 | `materials.preview_flow` | 执行 | `POST /api/v1/feature-06/preview_flow` |

## 插件、设备和订阅

入口 `/feature-01`、`/automation`、`/reports`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 报告订阅选项 | `subscriptions.report_options` | 查询 | `GET /api/v1/report-subscriptions/options` |
| 我的报告订阅 | `subscriptions.reports` | 查询 | `GET /api/v1/report-subscriptions` |
| 新建报告订阅 | `subscriptions.create_report` | 执行 | `POST /api/v1/report-subscriptions` |
| 修改或停用报告订阅 | `subscriptions.update_report` | 执行 | `PATCH /api/v1/report-subscriptions/{subscription_id}` |
| 连接及授权范围 | `credentials.list` | 查询 | `GET /api/v1/agent-credentials` |
| 签发独立令牌 | `credentials.issue` | 执行 · 本人 | `POST /api/v1/agent-credentials` |
| 吊销令牌 | `credentials.revoke` | 执行 | `DELETE /api/v1/agent-credentials/{credential_id}` |
| 调整令牌权限 | `credentials.scopes` | 执行 · 本人 | `PATCH /api/v1/agent-credentials/{credential_id}/scopes` |
| 轮换独立令牌 | `credentials.rotate` | 执行 · 本人 | `POST /api/v1/agent-credentials/{credential_id}/rotate` |
| 查看插件配对请求 | `pairing.get` | 查询 | `GET /api/v1/plugin-pairing/{ident}` |
| 同意设备配对 | `pairing.approve` | 执行 · 原页 | `POST /api/v1/plugin-pairing/{ident}/approve` |
| 拒绝设备配对 | `pairing.deny` | 执行 · 原页 | `POST /api/v1/plugin-pairing/{ident}/deny` |
| 插件设备列表 | `devices.list` | 查询 | `GET /api/v1/devices` |
| 请求设备执行任务 | `devices.request_run` | 执行 | `POST /api/v1/tasks/{task_id}/request-run` |
| 撤销执行请求 | `devices.cancel_run` | 执行 | `POST /api/v1/run-requests/{ident}/cancel` |
| 任务订阅列表 | `subscriptions.list` | 查询 | `GET /api/v1/integrations` |
| 取得桌面客户端下载文件 | `subscriptions.desktop` | 查询 | `GET /api/v1/integrations/desktop/{filename}` |
| 创建任务订阅 | `subscriptions.create` | 执行 | `POST /api/v1/integrations` |
| 停止任务订阅 | `subscriptions.delete` | 执行 | `DELETE /api/v1/integrations/{subscription_id}` |
| 插件、设备和订阅概览 | `automation.overview` | 查询 | `GET /api/v1/automation` |
| 暂停设备 | `devices.pause` | 执行 | `POST /api/v1/devices/{device_id}/pause` |
| 恢复设备 | `devices.resume` | 执行 | `POST /api/v1/devices/{device_id}/resume` |
| 断开设备 | `devices.disconnect` | 执行 | `POST /api/v1/devices/{device_id}/disconnect` |
| 切换为自动领取 | `devices.automatic` | 执行 | `POST /api/v1/devices/{device_id}/automatic` |
| 切换为仅指定任务 | `devices.directed` | 执行 | `POST /api/v1/devices/{device_id}/directed` |

## 账号、模型、邮件与系统设置

入口 `/settings`

| 前端操作 | 插件 action | 调用 | 接口 |
| --- | --- | --- | --- |
| 本人资料 | `account.me` | 查询 | `GET /api/v1/auth/me` |
| 设置本人性别，`gender` 可填 `male`、`female` 或 `null` | `account.gender` | 执行 | `POST /api/v1/auth/gender` |
| 切换界面语言 | `account.language` | 执行 | `POST /api/v1/auth/locale` |
| 退出当前网页账号 | `account.logout` | 执行 · 本人 | `POST /api/v1/auth/logout` |
| 修改登录密码 | `account.password` | 执行 · 本人 | `POST /api/v1/auth/password/change` |
| 申请绑定邮箱 | `account.email_request` | 执行 | `POST /api/v1/auth/email/bind/request` |
| 确认绑定邮箱 | `account.email_confirm` | 执行 · 本人 | `POST /api/v1/auth/email/bind/confirm` |
| 请求验证邮箱 | `account.verify_request` | 执行 | `POST /api/v1/auth/email-verification/request` |
| 确认验证邮箱 | `account.verify_confirm` | 执行 · 本人 | `POST /api/v1/auth/email-verification/confirm` |
| 发信账号列表 | `mail.list` | 查询 | `GET /api/v1/mail-accounts` |
| 新建发信账号 | `mail.create` | 执行 | `POST /api/v1/mail-accounts` |
| 修改发信账号 | `mail.update` | 执行 | `PATCH /api/v1/mail-accounts/{account_id}` |
| 发送测试邮件 | `mail.test` | 执行 | `POST /api/v1/mail-accounts/{account_id}/test` |
| 通知队列 | `mail.notifications` | 查询 | `GET /api/v1/notifications` |
| 重试通知 | `mail.retry` | 执行 | `POST /api/v1/notifications/{notification_id}/retry` |
| 核对发送结果 | `mail.resolve` | 执行 | `POST /api/v1/notifications/{notification_id}/resolve` |
| 模型配置 | `models.get` | 查询 | `GET /api/v1/model-config` |
| 修改供应商与模型配置 | `models.update` | 执行 · 本人 | `PUT /api/v1/model-config` |
| 测试模型 | `models.test` | 执行 | `POST /api/v1/model-config/test` |
| 运维状态 | `operations.status` | 查询 | `GET /api/v1/operations/status` |
| 操作日志 | `operations.logs` | 查询 | `GET /api/v1/operations/logs` |
| 维护保留策略 | `operations.retention` | 执行 | `PUT /api/v1/operations/retention` |
| 备份文件清单 | `operations.backup_files` | 查询 | `GET /api/v1/operations/backups/{backup_id}/files` |
| 预览清理范围 | `operations.cleanup_preview` | 执行 | `POST /api/v1/operations/cleanup/preview` |
| 确认执行清理 | `operations.cleanup` | 执行 · 本人 | `POST /api/v1/operations/cleanup` |
| 创建备份 | `operations.backup` | 执行 | `POST /api/v1/operations/backup` |
| 备份列表 | `operations.backups` | 查询 | `GET /api/v1/operations/backups` |
| 恢复预演 | `operations.restore_preview` | 执行 | `POST /api/v1/operations/backups/{backup_id}/restore-preview` |
| 查看设置变更请求 | `settings.change` | 执行 · 原页 | `GET /api/v1/workspace-change/{ident}` |
| 确认设置变更 | `settings.confirm_change` | 执行 · 原页 | `POST /api/v1/workspace-change/{ident}` |
| 授权第三方客户端 | `account.oauth` | 执行 · 原页 | `POST /oauth/authorize` |
