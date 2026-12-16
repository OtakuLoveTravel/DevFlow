# F02 权限预览与离职交接

入口在「团队与项目 → 成员档案 → 权限预览与离职交接」。仅组织管理员本人在 Web 使用，禁止办理自己的离职。Codex、Claude Desktop、CodeBuddy、Cursor 均不开放代办写工具。普通停用登录仍沿用原有功能，不撤销独立凭证或订阅。

1. 选成员，再选模拟角色。保留当前项目和团队关系，按任务服务列出该角色可见的项目、任务数和草稿管理权。组织只读可以查看全组织业务。成员、主管的实际范围由已有项目和团队授权决定，单纯模拟不会写权限。
2. 查看影响清单。先在组织管理移交项目唯一负责人、团队主管，完成冻结中的跨端交接。另行核对在途邮件，停止外部进程。离职会撤销本人凭证及本人代发的凭证，请先为受影响的其他人换发。本人拥有的开发活动来源、关联发信账号、包含该成员的报告订阅及自动规则将停用，需由新负责人复核后重设。
3. 为每个未结工作选择活跃项目成员，不能造成自验。确认后先撤销访问、关闭登录并要求重新启用后修改密码，逐项转移职责、清除自主执行授权，再移除项目和团队关系。历史交付与署名保留。操作不会在外部设备上直接停机，已经提交给邮件服务器的消息不能追回。
4. 如果中断，检查历史里的失败码和剩余步骤，处理租约等冲突后重新预览、确认。已成功的步骤保留，重试不恢复旧凭证。同一管理员同一请求编号和原参数重发只返回原回执。数据库事务本身无法提交时以重查结果为准。

接口均以 `/api/v1/offboarding/{user_id}` 开头。GET 获取清单、版本和最近十次回执，GET `/permissions/{role}` 模拟角色，POST `/confirm` 接受 request_id、preview_version、replacements（任务 ID 到成员 ID）。确认需要登录会话及 CSRF，过期版本拒绝。迁移 0030 新增脱敏回执表。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/offboarding/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests/test_offboarding.py backend/tests/test_organization_report_permissions.py
```

已验合成数据库、并发确认、真实 HTTP 路由在内存测试客户端的登录与 CSRF 校验、四个模拟凭证失效和 0030 独立升降级。四类客户端实际断连、邮件服务器在途投递及生产恢复仍需独立核验。
