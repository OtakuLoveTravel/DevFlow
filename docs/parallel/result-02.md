# 会话 02 个人工作台交接

基线 3a79318，工位由主控接管。按[会话任务书](session-02.md)和[接口记录](contract-02.md)交付 F03、F04、F15a、F15b。主控已挂载前后端入口。本轮使用隔离合成数据，未提交、推送、部署或安装到宿主。

## 逐项实现与验证

| 工作包 | 实现 | 已验与限制 |
| --- | --- | --- |
| F03 | [计划服务](../../backend/src/task_center/today_plan.py)、[0032 迁移](../../backend/migrations/versions/0032_feature02.py)、[今日计划](../../frontend/src/components/PersonalPlan.vue)。私有速记、最多三项、拖动和按钮调序、跨日复用、等待对象、延后、定时提醒、超载、日期切换、个人导出、预览转草稿 | 另一个成员与管理员查询、导出和任务搜索隔离，重复请求、过期版本、第四项、个人改动不影响团队优先级、草稿唯一性均有测试。按北京时间归日，提醒在打开页面内展示。日期选择用于个人安排，团队状态始终取当前授权快照。 |
| F04 | [解析器](../../backend/src/task_center/quick_capture.py)、[快捷表单](../../frontend/src/components/QuickDraft.vue)。Alt+N 新标签页，项目及同名人员消歧、类型、主责团队、执行人、验收人、日期、优先级、标准、模板版本、推荐、同名查重，手工填写与批量原子保存 | HTTP、MCP 同句候选、缺项、跨周、无权项目、模板过期、重复请求及批量失败回滚通过。规则解析不需要模型。多项用单独一行三个短横线分隔，同批同项目，最多 20 项。仅保存草稿。查重限可见同标题，未接语义相似度。 |
| F15a | [用途引导](../../frontend/src/components/OnboardingPanel.vue)。个人、研发、实施、AI、多项目，显示示例与对应首个操作，可跳过，不依赖插件。服务端按账号保存用途 | 空白成员从用途选择、速记、草稿、主管发布、本人开工送验到主管验收并回看测试通过。只读、无项目、已有任务、跳过分别验证。未进行陌生用户计时。 |
| F15b | [手机任务区](../../frontend/src/components/PersonalMobile.vue)、[本地草稿](../../frontend/src/personal.ts)、[安装清单](../../frontend/public/assets/personal.webmanifest)。拍照、相册、本地听写、回复、风险、详情、同源确认、验收和离线提示 | 375 像素 Chrome 实测取消相机选择、相册上传合成 PNG、详情、回复、断网手动保存、重载恢复、切换账号清屏。确认链接按用户、授权、过期、任务与交付版本复核。未实测物理相机权限、本地语音包、手机安装与跨设备跳转。 |

## 使用和安全边界

1. 登录后进入「效率工具 → 今日计划」或打开 `/feature-02`。速记保存后可置顶和调整顺序。转草稿前删除私人内容，核对标题、描述及分享字段。既有只读账号按公共权限在任务中心维护本人创建的任务。
2. [HTTP 和 MCP 适配](../../backend/src/task_center/feature02.py)使用 `/api/v1/today`。GET 提供 plan、export、options/{project_id}。POST 提供 capture、note、preferences、suggest、duplicates、drafts、reply/{task_id}。写入由登录身份、CSRF、request_id、适用版本和业务权限保护。关闭页面后数据仍在，登录用户仍可通过 GET /api/v1/today/export 导出自己的记录。降级保留 0032 数据表，勿直接执行会删表的 downgrade。
3. 已配对插件通过工具发现调用 get_started、get_today_plan、capture_work、suggest_task_draft。本人签发凭证需要 workbench:read，速记写入另需 tasks:create。按组读取计划，默认每组 20 项，上限 50，按 next_offset 翻页。工具不执行任务，不创建租约。核对 get_task_form_options，获准时用 recommend_assignees，用户确认后用 create_task 或 draft_tasks。未连接时沿用插件配对入口。禁止将私人速记自动分享到团队。
4. 安装需安全上下文。服务工作线程只拦截 /feature-02 页面导航失败，返回静态重试页。无后台排队、不缓存接口和附件。仅手动选择的文本草稿用 AES-GCM 加密存入当前标签页 sessionStorage，登录会话变化后不可恢复。语音依赖本地识别，缺少支持时可键入。关闭标签页或退出前请先联网保存。

## 验收证据

仓库根目录执行以下命令。环境使用独立合成数据目录。

```bash
mkdir -p .agent-tmp/office-dev/02
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/02/data" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/test_today_plan.py -q --tb=short backend/tests/test_plugin_workbench.py backend/tests/test_migrations.py
cd frontend
npm test -- tests/onboarding.test.ts tests/workbench.test.ts
node_modules/.bin/vue-tsc --noEmit --strict --skipLibCheck --target ES2022 --module ESNext --moduleResolution Bundler --resolveJsonModule --types vite/client,node src/components/Feature02.vue src/personalEntry.ts tests/onboarding.test.ts
```

- 2026-12-16 后端 33 项通过，包含[本轮 12 项](../../backend/tests/test_today_plan.py)、原插件工作台和迁移回归。前端 17 项通过，包含[入门与离线测试](../../frontend/tests/onboarding.test.ts)和原工作台测试。模块 vue-tsc 退出码 0。
- Chrome 使用独立合成账号和真实路由，375 像素屏幕页面宽度 375。1280 像素下从点击快速建单至出现草稿号的自动化用时为 0.185、0.191、0.189 秒，中位数 0.189 秒。未计人工输入思考时间。Alt+N、离线重载和跨账号清屏通过。隔离服务已停止。
- Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor 均未安装到真实宿主。已验共享 MCP 分发、浏览器和服务层。真实设备安装、插件跳转、人工首单和计时待主控安排。全量构建、全量测试与发布由主控统一处理。
