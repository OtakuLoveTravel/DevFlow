# DevFlow 并行开发总控

2026-12-16，依据 [v1.3 产品设计](../devflow-product-design.md)与[阶段计划](../superpowers/plans/2026-12-16-devflow-product-roadmap.md)。在仓库根目录 master 共享工作区执行，不创建分支或工作树。任务书包含整个路线及当前可并行交付的增量，按依赖推进。见[集成记录](progress.md)。

## 会话与独立启动入口

| 编号 | 任务书 | 工作包 | 启动提示词 |
| --- | --- | --- | --- |
| 00 | [集成与权限](session-00.md) | F02 F16 F17 F19 | [复制启动](start-00.txt) |
| 01 | [插件接入](session-01.md) | F01 F18 | [复制启动](start-01.txt) |
| 02 | [工位与个人工作台](session-02.md) | F03 F04 F15a F15b F19 | [复制启动](start-02.txt) |
| 03 | [收件箱与增量事件](session-03.md) | F05 F09 F19 | [复制启动](start-03.txt) |
| 04 | [数据聚合与报告](session-04.md) | F06 F07 F14 F19 | [复制启动](start-04.txt) |
| 05 | [执行与交接](session-05.md) | F11 F12 F13 F19 F20 | [复制启动](start-05.txt) |
| 06 | [内容模板与知识](session-06.md) | F08 F10 F20 | [复制启动](start-06.txt) |

## 调度与写入约定

- 主控 00 持有公共文件写入权。01～06 为同一项目下六个独立 Codex 桌面会话，已同时启动，按 S0～S5 依赖完成分工内的全部功能。新会话先核对交接记录，避免同一模块多写者。
- 开始和结束检查 Git。已有变更在原文上最小增量修改，禁止全局格式化、重置、暂存或提交。每个会话独立临时目录、数据、端口和日志，测试使用合成数据，不向外部发送业务资料。
- 前端目录为 frontend/src，组件在 components/，测试在 frontend/tests/。后端目录为 backend/src/task_center，测试在 backend/tests/。00 持有 0030；01～06 分别持有 0031～0036。B、V、T 分别指后端模块、前端组件、后端测试目录。服务层判权，涉及写入必须校验状态、版本、租约与幂等规则。
- 所有模块覆盖 Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor。逐端区分本机安装、工具调用、可视组件、受控写入、执行和 Web 回退。未实测写待验，不能假定插件等于后台执行器。

## 全量写入分工

各会话持有对应的 featureNN.py、FeatureNN.vue、独立模型与专项测试，向 00 报告公共依赖。00 挂载 /feature-NN 页面和 /api/v1 路由、管理迁移模型注册与联调。01 维护 MCP 扩展工具发现、调用、权限与幂等注册。00 负责办公室组件和聚合，03 提供事件，05 提供执行会话，06 提供模板预演。详见[插件契约](contract-01.md)、[工作台](contract-02.md)、[执行](contract-05.md)、[模板](contract-06.md)。

## 办公室共享接口

`GET /api/v1/team-flow?project_id=...` 由 00 注册。00 接管 04 的 `team_flow.build_team_flow(db, actor, project_id=None)`。返回 `{as_of, desks, handoffs}`。只读、按请求身份过滤。时间是带时区 ISO 字符串。无权项目不得返回业务数据。

```ts
export interface OfficeTask {
 id:string; number:string; title:string; status:string; priority:string
 role:'execute'|'review'; blocked:boolean; updated_at:string
}
export interface OfficeDesk {
 id:string; name:string; complete:boolean; current:OfficeTask|null; parallel:OfficeTask[]
 queue:OfficeTask[]; waiting:OfficeTask[]
}
export interface OfficeHandoff {
 id:string; from_id:string; to_id:string; task_id:string; number:string; at:string
}
```

主控在 `frontend/src/office.ts` 导出以上类型。00 接管 02 初版组件 `OfficeScene.vue` 接收 `desks:OfficeDesk[]`、`handoffs:OfficeHandoff[]`（仅新事件）、`selected:string`，发出 `select(id:string)`。一个工位对应一个成员。当前执行中优先，排队仅含其他可处理工作，阻塞和待验收单列。仅 complete 且所有工作清空允许摸鱼。交接事件来自已有交付，不伪造会话。

03 的 `OfficeInbox.vue` 接收 `desk:OfficeDesk|null`，发出 `open(id:string)`。05 提供 `execution_status.public_execution_status(db, task_ids, actor)`，仅处理主控已授权的本人任务，返回按任务 ID 的脱敏映射。06 的 `OfficeTemplates.vue` 无必填属性，仅预览，不派发。所有组件独立样式与中英文，不修改全局注册。

## 验证与交接

仓库根目录使用安装好的依赖，按模块缩小范围。全量测试和构建由主控串行协调。

```bash
git status --short --branch
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/00/data" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests -q
npm --prefix frontend test
npm --prefix frontend run build
git diff --check
```

交接需说明实际完成、未验证项、证据、风险与下一步。模块测试通过后再进入集成，严禁用原型或模拟测试代替真实宿主验收。
