# 首期功能与本地验收记录

> 本文保留当时的验证记录。当前版本已取消任务工时填报和统计，现行行为见[任务范围和日期筛选](member-task-authoring.md#任务范围和日期筛选)。

## 现行演示脚本（2026-12-30）

脚本会写入任务或验收结果。每条脚本单独启动全新本机演示实例，使用临时数据目录、独立数据库和演示账号，设置 `TASK_CENTER_SEED_DEMO=1`，禁用定时投递。使用当前前端构建，安装 Playwright 与 Chrome。下表从仓库根目录运行，URL 指向本机演示服务，执行后丢弃该实例。

| 命令 | 核验内容 |
| --- | --- |
| `TASK_CENTER_TEST_URL=http://127.0.0.1:8000 DEVFLOW_BROWSER_CHANNEL=chrome .venv/bin/python tests/e2e/release_demo.py` | 中文验收后核对团队周报。10 行以内直接找任务，超过 10 行按编号搜索，回到两版交付。 |
| `TASK_CENTER_TEST_URL=http://127.0.0.1:8000 .venv/bin/python tests/e2e/mcp_live.py` | 合成执行人确认前拒绝领取。确认后更新进度，拒绝 TXT 主交付，上传 DOCX，送验并重放，检查跨项目拒绝。 |
| `TASK_CENTER_TEST_URL=http://127.0.0.1:8000 .venv/bin/python tests/e2e/smoke.py` | 分角色登录，检查报告范围及布局，再用工单走完发布、执行、退回、重交和验收。 |
| `DEVFLOW_DEMO_URL=http://127.0.0.1:8000 .venv/bin/python tests/e2e/public_demo_browser.py` | 服务端用 `TASK_CENTER_DEMO_LOCALE=en-US` 初始化。核对 v1 退回、v2 证据、验收状态与周报回链。可用 `DEVFLOW_DEMO_CHROME` 指定 Chrome 可执行文件。 |

## 历史验收范围

日期：2026-12-11。范围：两份v0.2文档首期功能、已批准架构及本轮前移的在线MCP执行接口。SSO、KDocs在线持续同步、规则自动发布和仓库执行属于设计中的后续扩展。本地Excel迁入与项目客户扩展的最新验收见 [真实台账迁入](data-import.md)，本轮新增功能验收见 [项目协作验收](project-workflow.md)。以下保留首期历史验证记录。

## 1. 交付与运行

Python后端、Vue工作台、SQLite WAL、附件、迁移与在线MCP均已实现并在本地启动。工作台为 `http://127.0.0.1:8000`，REST文档 `/docs`，MCP `/mcp`，健康检查 `/health/ready`。演示账号见 [README](../README.md)。

数据库迁移版本为 `0007`；请求使用独立Session、短写事务、乐观版本和持久幂等。文档解析在有界线程池执行。启动配置尊重 shell > `.env` > 本地演示默认值，不以演示配置覆盖正式配置。

## 2. 实际执行结果

| 验证 | 结果 |
| --- | --- |
| `PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests -q` | 131 passed，10.50秒 |
| `npm --prefix frontend test` | 15 passed |
| `npm --prefix frontend run build` | TypeScript和Vite构建成功 |
| 根虚拟环境执行 `uv sync --project backend --frozen` | 锁定依赖及项目安装成功 |
| `git diff --check`、compileall、`bash -n scripts/dev.sh` | 通过 |
| `tests/e2e/smoke.py` | Chrome真实缺陷五字段、发布、成员工时、送验、退回、第二版送验及验收通过；JS异常0 |
| `tests/e2e/mcp_live.py` | 实际HTTP官方SDK发现、读取、新建、领取、进度、工时、上传、送验通过；重放相等，跨项目拒绝 |
| `frontend/tests/assistant_live.py` | 草稿差量编辑、精确人工字段保护、勾选发布成功；JS异常0 |
| `frontend/tests/recommendation_live.py` | 只查看推荐后直接下拉改选仍带批次；审计 `overridden=true`；JS异常0 |

后端参数化执行数：API 8、核心18、扩展58、文件4、MCP 38、迁移1、启动配置4，共131。MCP契约测试覆盖2026-07-28与2025-11-25两协议；实际网络闭环使用2026-07-28。

## 3. 需求验收对照

| 验收项 | 实现及证据 |
| --- | --- |
| 组织与权限 | 两团队三项目及跨团队成员；职责、技能、容量、请假、邀请及退出；Web/API/MCP/文件/导出越权回归 |
| 统一工单 | 四类结构化字段及模板；草稿可待补；发布检查主责、验收人、非空标准和交付物；空白不能绕过 |
| 状态与计划 | 草稿至验收、取消、改派、延期、阻塞、实际测试/上线登记；五种计划日期完整存历史；原工时不转移 |
| 附件及交付 | 来源默认隐藏、按任务分享、多任务来源关联、发布后固定模板；必交文件校验；退回再送验保留每版产出 |
| 推荐审计 | 项目/可用性过滤，技能/容量/冲突解释，并列不自动派发；候选批次、推荐人和最终选择者留痕 |
| 项目协作 | 本人或参与任务详情；获授权项目最小进度视图不扩大标准、附件或工时备注权限 |
| 在线Agent | 独立Bearer、scope/项目/任务类型、来源显式授权、轮换吊销、执行租约、幂等、HTTP文件传输与自动送验 |
| 内置助手 | 私有历史、连续对话、持久SSE、停止重试、证据、草稿差量编辑与部分发布、授权进度/工时/成果回填 |
| 多模型数据边界 | OpenAI Responses、兼容Chat Completions、Anthropic Messages；敏感材料逐轮检查会话及全部来源项目对实际供应商授权 |
| 邮件和周报 | TLS/STARTTLS、授权码/OAuth2、个人所有权、团队/项目路由、出队权限复核、失败与不确定发送处置；北京时间周期、固定快照、逐人分类和投递去重 |
| 统计与导出 | 甘特、需求缺陷、阻塞逾期、计划/实际工时；按验收日和原填报人发生日统计；列表/单条/批量/固定周报/月年自定义区间Word/Excel，公式防护及下载复核 |
| 运维一致性 | 并发领取只成功一次、每日工时竞争上限、旧版本与过期租约拒绝；在线备份/校验/独立恢复、异步导出再生、迁移升级保留数据、配额及健康检查 |

## 4. 真实服务与恢复证据

- 用户提供的内网兼容服务连接测试成功，默认 `Qwen3.8`。上传合成DOCX，经真实模型得到恰好两张有出处草稿，SSE包含工具进度、增量、草稿预览和完成事件，两张均保留来源关联。
- 用户明确授权后，仅向提供的QQ发件账号本人发送一封验证测试邮件。HTTP 200、`sent=true`、账号active。未向其他真实地址发送测试邮件。
- 同团队同周重复生成返回同一快照和截止时间，只有一条合成 `.local` 收件人的preview通知；Word/Excel可解析，用户文本单元格没有公式。
- 真实异步导出完成且可下载。在线备份恢复至新的空目录，恢复了备份当时17张任务、2份文件，数据库完整性ok；导出缓存复位pending可按原快照再生。数量仅为当时快照，不是固定业务规模。
- 独立审查发现的权限、敏感外发、邮箱、草稿、推荐、周报及统计问题已修复；最终受限复核确认剩余五条边界全部闭合。

内部报告、截图和实际输出位于 Git 忽略的 `.agent-tmp/implementation/`；真实配置和密钥未进入版本控制。

## 5. 测试维度覆盖

每维列3个可核对的代表案例；用例可覆盖多个维度。完整用例见 `backend/tests/`，不存在未说明的“仅测正常路径”替代。

| 维度 | 代表数 | 自动化用例 |
| --- | --- | --- |
| 主流程 | 3 | `test_api_workflow_and_detail_history`、`test_claim_progress_work_and_submit_round_trip`、`test_weekly_export_uses_fixed_snapshot_and_requires_existing_snapshot` |
| 边界 | 3 | `test_attachment_binding_cannot_exceed_quota`、`test_whitespace_delivery_requirements_are_missing`、`test_beijing_period_boundary` |
| 非法输入 | 3 | `test_schema_rejects_unknown_parameters_and_invalid_progress`、`test_report_rejects_invalid_periods`、`test_external_relationship_xml_variants_rejected` |
| 异常环境 | 3 | `test_smtp_missing_secret_does_not_send`、`test_model_partial_eof_is_error_not_success`、`test_online_backup_and_independent_restore_reject_corruption` |
| 并发/幂等 | 3 | `test_concurrent_daily_work_limit`、`test_concurrent_claim_only_one_succeeds`、`test_builtin_write_tools_use_durable_logical_idempotence` |
| 权限 | 3 | `test_file_sharing_and_task_type_grant_must_match_same_link`、`test_sensitive_material_requires_all_original_project_grants`、`test_api_member_cannot_escalate_or_create` |
| 状态 | 3 | `test_invalid_state_and_scope`、`test_lifecycle_and_rework_history`、`test_uncertain_notification_cannot_be_retried_without_review` |
| 兼容/恢复 | 3 | `test_fresh_and_existing_volume_upgrade_preserve_data`、`test_restore_resets_regenerable_export_cache`、`test_official_sdk_client_lists_and_creates_tasks`的两协议参数 |

## 6. 容量与性能

独立临时SQLite合成20成员、5项目、5,000任务，消除列表N+1后：成员20条0.0101秒，主管5,000条0.1138秒，均12条SQL。未写演示卷。这是本机服务查询结果，不代表网络延迟或20客户端同时压测保证；并发正确性由独立Session测试另验。

## 7. 亲验步骤及外部验证限制

1. 用管理员演示账号创建缺陷，填写负责人、验收人、标准和交付物，保存并发布。
2. 用对应成员登记工时、上传产出、送验；主管退回后再次送验，查看两版交付历史。
3. 在设置创建Agent凭证，按 [MCP契约](mcp-contract.md) 执行在线闭环；演示环境可运行 `tests/e2e/mcp_live.py`。
4. 生成固定周报并导出；后续实时工单变化不改旧快照。生成备份后使用恢复脚本恢复至新空目录。

未执行的真实外部验证：没有Anthropic真实凭证或现代邮箱OAuth账号，相关适配使用受控流/认证样本验证；本机未安装Docker，单容器配置已提供，未声称镜像构建或新容器启动已通过。未连接公司SSO、真实业务系统或仓库。

前端构建有Element Plus包体积提示（gzip约388KB），类型检查和构建成功。配置部署仍按公司HTTPS入口、真实组织授权与数据规则实施。
