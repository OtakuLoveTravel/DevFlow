# 06 交付与验证记录

- 已完成七类场景只读样例及双语预演，Vitest 4 项通过，独立 vue-tsc 通过。
- [对接约定](contract-06.md) 已提供 05 和主控。后端材料、知识、模板首轮用例已复现模块缺失，正在实现。
- 未接入真实宿主，未操作业务数据。05 负责实例运行和干预，01 负责公共 MCP 注册，00 负责入口与全量验证。
- 第二轮：0036、独立服务、Web/MCP 入口和首批后端 4 项通过。后续补充浏览器、权限与迁移验收。
- 第三轮：10 项后端测试通过，含 05 的 4 项编排测试、真实 MCP 分发及重放撤权、Web 登录与 CSRF、Word/Excel、整批回滚。独立 SQLite 的 0036 → 0035 → 0036 通过。隔离 Vite 构建通过，Chrome 390px 交互走合成 TestClient 登录、提取、建草稿、送审、切换管理员英语发布、配置四岗位、保存并预演通过。首次责任人标签定位失败后已补可访问名称并复测。
- 第四轮：精确适用版本回归已先红后绿，原先 v1 会命中 v1.1、v10。现对 applies 去首尾空白、忽略大小写后完整比较，空筛选保留全部。覆盖检索、导出和复核列表。

## 本轮交付

基线 3a79318，共用 master。仅新增或填充本模块文件，未暂存、提交、推送、部署。见[操作、参数、权限和合成示例](contract-06.md)。

| 工作包 | 已实现 | 边界和待验 |
| --- | --- | --- |
| F08 | 纪要、文档、表格、截图说明、转写文本提取；七类 v1 模板，中英可编辑预填；来源、疑问、依赖、相似任务、批次映射、部分选择、失败回滚、幂等；私有速记调用 02 | 规则按行提取，不做云端 OCR 或语音识别。语音转写需手填，截图原件沿用附件权限。Excel 台账保留原入口。仅在独立入口复用已有解析、附件和 TaskService，没有改写公共表单与助手 |
| F10 | 项目、客户及来源权限交集，授权任务标题检索与可见案例检索；验收交付预填、人工脱敏、送审、退回、修订、发布、停用、到期复核、引用反馈、导出；撤权或验收依据移除后重新判断，完整版本匹配 | 不建立外部索引或持久化搜索缓存，直接查授权任务和案例。未配置自动脱敏模型，发布前人工核对 |
| F20 定义与预演 | 研发、工单、文档、空白编辑入口，拖放及键盘表单、岗位、技能、负责人、队列及兜底、条件、汇合策略、失败路径、重试、超时、并发、工作区、人工验收；动态依赖图、候选与缺口、保存前模拟、版本预演、停用 | 任务执行及主管干预复用 05。未选分支人工协调，条件不满足转人工，不借模板授予任何执行或设备权限。发布前仍需核对实时权限、版本、工作区及租约 |
| 插件与集成 | 01 的公共分发器已注册 6 个工具，00 已挂载 Web 与路由，05 使用实际模板 API。功能经合成数据库、MCP 分发和独立页面测试 | Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor 的真实安装、调用、可视化、受控写入和执行均待验。未安装到真实宿主或使用真实业务数据 |

### 文件清单

- 后端 `backend/src/task_center/` 下的 `content06.py`、`feature06.py`、`flow_templates.py`、`material_drafts.py`、`knowledge.py`，及 `backend/migrations/versions/0036_feature06.py`。
- 前端 `frontend/src/` 下的 `officeTemplates.ts`、`content06.ts`，以及 `components/` 下的 `Feature06.vue`、`MaterialDrafts.vue`、`KnowledgePanel.vue`、`FlowEditor.vue`、`FlowPreview06.vue`、`OfficeTemplates.vue`。
- 后端测试 `test_material_drafts.py`、`test_knowledge.py`、`test_flow_templates.py`，前端测试 `office-templates.test.ts`、`feature06.test.ts`。文档 `contract-06.md` 与本记录。

### 最新验证

仓库根目录执行以下命令。后端 23 项通过，含本模块 13 项与 05 联测 10 项。前端 6 项通过。05 工作区和并发校验顺序问题已复测通过。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/06/data" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/test_material_drafts.py backend/tests/test_knowledge.py backend/tests/test_flow_templates.py backend/tests/test_orchestration.py -q
npm --prefix frontend test -- tests/office-templates.test.ts tests/feature06.test.ts
git diff --check
```

隔离目录 `.agent-tmp/office-dev/06/` 的 vue-tsc 配置、Vite 构建、空库迁移升降级、Chrome 390px 合成数据测试均通过。Chrome 使用独立模块构建和 FastAPI TestClient 拦截，验证登录、草稿选择、私有速记、送审、英语管理员发布、岗位配置、保存前模拟与保存后预演。全量应用构建和宿主验收交 00 统一协调。接手顺序为 00 核对路由及迁移，01 组织各宿主调用，05 核对执行与干预，06 保留定义和来源权限维护。
