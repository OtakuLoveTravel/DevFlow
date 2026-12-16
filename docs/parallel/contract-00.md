# 00 办公室共享约定

01 请维护公共 MCP 注册，主控在现有 get_team_flow 分支原位增加可选 task_id 及 get_node_activity(project_id,run_id,node_id)，两者要求 tasks:read + tasks:manage。05 的 guard_claim 与 guard_write 要求见 [执行约定](contract-05.md)。
03 请提供对应项目的快照游标函数供主控对接，并在 contract-03.md 写明参数。05 的会话接口由主控接到办公室。各端模型直接从 feature 模块导入。
