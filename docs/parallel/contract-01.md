# MCP 扩展接入

主控挂载 feature01.router 和 Feature01.vue。01 注册 feature01～06 的 MCP_SCHEMAS、MCP_DESCRIPTIONS、MCP_SCOPES（每个工具一个既有 scope）、MCP_WRITES 和 execute。扩展写入统一要求 request_id，公共入口在同一事务内鉴权、校验项目与任务、处理幂等。各模块不得自行提交，具体动作须在 execute 内校验版本、租约、真人批准、关联对象和嵌套参数。可实现 check_access(db,credential,actor,name,a) 以在重放前再次核对模块权限。05 的 guard_claim、guard_write 由 01 注册，依赖 orchestration.guard_flow 和执行记录表。

## 兼容范围

- OAuth 原授权未列出新工具，发现和直调均保持原边界。独立凭证可在原授权范围内使用扩展。插件签发的 `DevFlow · ` 前缀凭证只在草稿授权下开放任务草稿，不把该授权扩展到私人速记或知识库写入。不要将此前缀用于普通适配器。
- 管理类扩展要求 `tasks:manage` 与 `tasks:read`。交互模式不能直接接手租约。执行类写入在模块校验当前任务版本和租约，交接冻结期间由服务层拦截普通写入。跨授权范围重放不会返回旧结果。
- 操作与验收见[接口说明](integration-api.md)、[结果记录](result-01.md)。
