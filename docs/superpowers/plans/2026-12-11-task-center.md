# 研发任务中心 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** 实现架构定义的全部首期功能，启动本地服务并以真实页面、API、MCP 验证。

**Architecture:** FastAPI 模块化单体、Vue SPA、SQLite WAL；REST/MCP 共用业务服务；单容器。

**Tech Stack:** Python 3.13、FastAPI、SQLAlchemy、Vue 3、TypeScript、Vite。

**Spec:** docs/architecture.md、docs/mcp-contract.md。

## Global Constraints

- 用户已批准设计并要求自动审核，除 LLM 与邮箱配置外不询问；未提供配置时以预览/未配置模式运行，不伪造联网成功。
- 在 master 工作，不建分支/worktree；本轮未要求提交、推送或部署，不自动执行这些操作。
- SQLite WAL 本地存储，独立 Session，短事务，版本检查与持久幂等；普通 Agent 不发布或验收。
- 数据、附件、统计与导出必须复用对象级权限；上传、工时和交付保留历史。
- 按 spec 中的后续扩展边界，不实施 SSO、规则自动发布、仓库执行和 KDocs 同步。

## Review Focus

1. 未授权文件 ID、直接导出与统计不能泄漏跨团队数据；任务 1/3/4 验证。
2. 租约过期与任务改派后旧 Agent 写入必须失败；任务 2 验证。
3. 任务、工时、交付、通知重复提交不得重复产生；任务 1/2/3 验证。
4. 无供应商或 SMTP 时手工工作流仍可用；任务 3/4 验证。
5. 上传失败、DB 冲突、模型中断与备份恢复不能丢失已提交数据；任务 1/3/5 验证。

## Task 1：核心业务纵向切片（主 Agent）

Files: backend/src/task_center/core/{database,security,errors}.py、models.py、services.py、api.py、main.py；backend/tests/test_core.py。
Interfaces: docs/development-contract.md 定义模型与服务。
- [x] 编写并运行登录、项目隔离、任务发布、版本冲突、工时、交付退回再验收、模板权限测试，观察 RED。
- [x] 实现数据库、账号组织、任务状态、附件、计划与事件，跑 pytest 对应测试为 GREEN。

## Task 2：在线 MCP（独立 Agent）

Files: backend/src/task_center/entrypoints/mcp/、backend/tests/test_mcp.py。
Consumes: Principal、SessionLocal、TaskService；Produces: create_mcp_app()。
- [x] 编写工具发现、权限、幂等、租约、完整在线送验测试并观察失败。
- [x] 实现正式 SDK 服务及 Agent 凭证/上传适配，跑测试。

## Task 3：模型、邮件、报表运维（独立 Agent）

Files: backend/src/task_center/integrations/、backend/src/task_center/extended.py、backend/tests/test_extended.py。
Consumes: Base、Task/User/File 等模型、TaskService；Produces: router、register_models、scheduler_tick。
- [x] 先测通知不回滚、周报幂等、导出权限、草稿持久化与模型未配置、在线备份恢复。
- [x] 实现供应商流式适配、会话与草稿、邮箱、队列、周报快照、导出、备份及设置入口。

## Task 4：完整 Vue 工作台（独立 Agent）

Files: frontend/；Consumes: docs/development-contract.md REST 契约。
- [x] 先写 API 客户端错误/状态转换单元测试并观察失败。
- [x] 实现主管/成员工作台、任务完整操作、组织/项目/职责、甘特/统计/导出、Agent 对话、设置与 MCP 管理；构建和测试。

## Task 5：集成、部署、审核与真实验证（主 Agent + 独立审核）

Files: deploy/、scripts/、README.md、docs/acceptance.md、tests/e2e/。
- [x] 集成 API/MCP/前端和调度器，完成 Docker 与本地启动脚本。
- [x] 全量 pytest、前端测试与构建、Playwright 真实工作流、MCP 真客户端、并发及备份恢复测试。
- [x] 独立审核整个交付与需求，修复问题，受影响验证重跑。
- [x] 本地持续运行，给出入口、账号、实际测试结果与仅外部配置相关限制。

实施与验证结果见 [首期验收记录](../../acceptance.md)。Docker真实构建未执行：本机未安装Docker；未配置的Anthropic/OAuth以受控样本验证，未虚报外部联调。
