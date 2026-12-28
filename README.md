# DevFlow

**Self-hosted task handoffs and human review for teams using coding agents.**

让 Agent 的工作可以接手，让每次交付有证据、有人验收。A single task keeps the acceptance criteria, agent steps, handoff record and delivery versions together.

[Try with Docker](#try-with-docker) · [v0.1.0 release](https://github.com/OtakuLoveTravel/DevFlow/releases/tag/v0.1.0) · [See the recorded handoff](docs/parallel/codex-native.md) · [简体中文](README.zh-CN.md) · [English guide](README.en.md)

![30-second illustrated walkthrough: return a delivery, see the next owner, and inspect the new version](docs/assets/ui/handoff-preview.gif)

[Virtual office](docs/office-floor.md) · [Screenshots](docs/screenshots.md) · [Static screenshot](docs/assets/ui/office-replay-en-91f33e0e4b.webp) · [Social preview image](docs/assets/ui/devflow-social.png)

## Try with Docker

The public [v0.1.0 release](https://github.com/OtakuLoveTravel/DevFlow/releases/tag/v0.1.0) was tested on Linux amd64 and arm64. No registry login is required. Prefer to build it yourself? [Try from source](#try-devflow).

```bash
docker run --rm -p 127.0.0.1:8000:8000 --tmpfs /data:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700 -e TASK_CENTER_SEED_DEMO=1 -e TASK_CENTER_DISABLE_SCHEDULER=1 -e TASK_CENTER_DEMO_LOCALE=en-US -e TASK_CENTER_PUBLIC_URL=http://127.0.0.1:8000 ghcr.io/otakulovetravel/devflow:v0.1.0
```

Open [localhost](http://127.0.0.1:8000) and choose **Try the sample review**. Review v1’s return, inspect and approve v2, then open the weekly report. The manual demo login is `admin@example.local` / `Admin123!`. This demo binds to your machine only, uses fictional data and requires no model key. The database is discarded on exit. Do not use demo credentials or this temporary setup for team data; follow the [team deployment guide](docs/getting-started.md#为自己的团队部署).

中文体验：把命令中的 `en-US` 改成 `zh-CN`，点击「直接体验示例验收」。不用 Docker 时，也可以从[源码体验](#本地体验)。

## 从你的角色开始

[系统界面导览](docs/screenshots.md) · [团队操作手册（PDF）](docs/DevFlow团队操作手册.pdf) · [可编辑手册（Word）](docs/DevFlow团队操作手册.docx)

下方截图来自当前源码的独立演示环境。上方 Docker 命令使用固定发布版本，体验新版虚拟办公室请按[源码步骤](#本地体验)启动。

| 你想知道什么 | 打开哪里 | 可以做什么 |
| --- | --- | --- |
| 第一次用，如何记一件事？ | [我的任务 → 今日计划](docs/first-use.md) | 选择添加待办、补录已完成或私人速记。本人办理无需授权 AI |
| 今天先做哪件事？ | 我的任务 → 今日计划 → 个人简报 | 点开待验收、待处理或等待的明细。受阻时可以直接查看下一项 |
| 哪些交付等我验收？ | 工作总览 → 我验收 | 查看送验版本，核对附件和完成要求，写明通过或退回的理由 |
| 这周完成了哪些任务？ | [我的任务 → 任务列表 → 已完成](docs/member-task-authoring.md#任务范围和日期筛选) | 展开「筛选与排序」，按实际完成时间选本周。需要测试的任务可点「转测试」核对接手人后再发布 |
| 派单前怎么查假期？ | [团队休假](docs/calendar-and-leave.md) | 查看同事的请休假日期。分派时也会标出假期，是否指派由你决定 |
| 跨部门的工作卡在哪里？ | [虚拟办公室](docs/office-floor.md) | 按项目、部门或人员定位工位，从阻塞任务找到需要协调的人 |
| 计划还有没有余量？ | 计划与甘特 | 展开项目，对照开发与测试的起止日期，切换到看板与日历 |
| AI 上次做到哪一步？ | 任务中心 → 执行进度 | 查看执行设备和已上报的步骤，核对换设备前的停止状态与交接材料 |
| 周报中的成果能否复核？ | 报告中心 | 先看个人或团队报告，再到工作记录核对任务、提交和交付证据 |

页面和操作随账号权限变化。个人计划、按规则拆分材料、人工验收和常规报告都可以在没有 AI 模型的情况下使用。

![管理员工作总览，优先事项、未来七天到期安排和项目风险](docs/assets/ui/overview-c516b407e5.webp)

## 跟一张任务走完一次交付

客户反馈「导出表格的列顺序和页面不一致」。产品、研发和测试可以围绕同一份样表完成下面四步。

1. **从材料建单。** 把纪要交给右上角的任务助手，或在「任务中心 → 批量建单」逐行整理待办。核对建议后保存草稿，补上负责人和验收人，再决定何时发布。
2. **写清通过条件。** 例如，单次和批量导出都要按“客户名称、订单号、金额”的顺序生成文件。送验时附两份脱敏样表和回归结果。负责人可以在甘特图里给回归预留时间。
3. **协调阻塞。** 测试缺一份批量样表时，在任务里记录原因。主管从虚拟办公室打开相应工位，查看当前工作和排队事项，再联系能提供样表的人。
4. **逐版验收。** 第一版只修好了单次导出，验收人附上批量导出的失败样例并退回。第二版提交后，按原条件复核两个文件。后续需要说明修复范围时，直接查看交付版本和验收意见。

![批量建单，从示例纪要提取支持、研发和测试待办](docs/assets/ui/drafts-7ec9cd821f.webp)

[任务列表](docs/assets/first-use/tasks.png) · [项目排期](docs/assets/ui/timeline-3fa51f7a7d.webp) · [工位工作队列](docs/assets/ui/office-drawer-6c9c3fb747.webp) · [交付步骤回放](docs/assets/ui/office-steps-0223c69c1e.webp)

## 在虚拟办公室跟进交接

打开「协作 → 虚拟办公室」，点工位看在做、排队和等待事项。点放大镜可以按部门找人、回看交接，或切到脱敏大屏。工位按可见成员自动排列。墙钟和窗外光线可跟随[部署城市](docs/office-floor.md#部署城市与天气)。

![七人虚拟办公室，工牌标出进行中、待验收和休假状态](docs/assets/ui/office-scene-953b7e1fdf.webp)

[四人演示库](docs/assets/ui/office-live-13425eaf7c.webp) · [工位动作](docs/assets/ui/office-workstations-d1750e7607.webp) · [交接回放](docs/assets/ui/office-replay-c7f9427f9e.webp) · [雨夜示例](docs/assets/ui/office-rain-c930f19255.webp)

## 网页、桌面和插件怎么选

网页适合管理团队、项目、客户和实施记录。日常处理待办时，成员也可以用桌面工作台连接同一台 DevFlow 服务。macOS 支持本机构建，Windows 提供试用构建，实际可用版本取决于团队提供的安装包。使用浏览器即可完成日常协作。

开发人员还可以在熟悉的编辑器或命令行里查询任务。网页和插件使用同一个账号时，插件仍受配对授权范围限制。

## 插件、任务订阅和执行交接

| 场景 | 入口 | 操作边界 |
| --- | --- | --- |
| 想把对话整理成任务 | 任务助手 | 选择项目和材料，检查任务建议。确认创建后得到草稿，发布另行确认 |
| 在对话里查任务 | 插件与订阅 → 插件与设备 | 选客户端、安装插件、核对设备码和项目。默认只读，查任务无需配置代码目录 |
| 在插件里维护项目、客户或实施记录 | 插件与设备 → 按本人账号使用平台 | 本人单独授权后按当前账号权限操作，见[页面与操作对照](docs/plugin-frontend-actions.md) |
| 让本机定时领任务 | 插件与订阅 → 任务订阅 → 订阅设置 | 为智能体配置一次个人订阅凭证，按个人工作区目录自动匹配或导入项目。任务确认允许 AI 执行后自动领取、送验和返工 |
| 让 Codex 接续一张任务 | 插件与订阅 → Codex 自动接力 | 在项目对话发起，核对任务、设备、有效期和次数后确认，可在同一页撤销 |
| 想换会话或设备继续 | 任务中心 → 执行进度 | 保存分支、提交、已做的验证和剩余步骤，确认原端停止，再核对接手环境 |

**设备离线只能说明暂时没有新上报。** 换设备前仍需确认原执行端已停止。任务交接记录帮助接手者还原进度，未提交的本地文件需要单独处理。

DevFlow 提供 Codex、Claude Desktop、CodeBuddy IDE 和 CodeBuddy Code CLI 的接入方式。Cursor 为实验性接入。各客户端支持的操作有差异，详见[插件指南](docs/agent-plugins.md)、[客户端能力对照](docs/parallel/client-matrix.md)和[双会话接力实测](docs/parallel/codex-native.md)。

## 从报告回到原始记录

日报回答今天推进了什么，周报帮助团队核对成果和下周安排，月报便于回顾跨周工作。按项目追查时，在「工作记录」中检查 Git 提交与任务号的关联、查看风险简报，或导出项目证据。

**代码提交、送验、验收和上线分别记录。** 一次提交能说明代码有改动，验收意见能说明哪一版符合要求。需要确认客户环境是否更新时，请再核对实施记录。

![报告中心的团队周报，包含本周完成事项、未完成原因和下周计划](docs/assets/ui/team-week-f993f29a51.webp)

## How DevFlow works

The screenshots show the current source tree. To try this office layout, [run the source demo](#try-devflow). The Docker command above runs a pinned release.

Start with **My tasks → Today** to choose up to three priorities. A team lead can open **Overview** to find overdue work, then select a desk in the **Virtual office** to see what is blocked and who can help. The floor plan uses visible accounts and team memberships. Desks stay the same size as the team grows. Open **Find and review** to filter by department or replay a handoff.

Suppose a customer reports that an exported spreadsheet has the wrong column order. Ask the **Task assistant** to draft follow-up tasks, or use **Tasks → Batch drafts** to split the notes by line. Specify that both single and batch exports must match the screen. If the first delivery fixes only one case, the reviewer can attach the failing sample and request changes. The next review starts with the same criteria and the earlier delivery still available.

Use the web app for team administration or connect a desktop client to the same service for daily work. The desktop project supports local macOS builds and trial builds for Windows. A paired client can read or act on tasks within its granted scope. Before resuming elsewhere, check the last reported step, the Git revision and confirmation that the previous executor stopped. In **Reports**, switch between personal and team results, then use **Work log** to check the commits and evidence behind a claim.

![English virtual office showing team rooms, individual desks and work that needs attention](docs/assets/ui/office-scene-en-2eed197d7c.webp)

[English walkthrough](README.en.md) · [Four-person demo](docs/assets/ui/office-live-en-6e2057fce3.webp) · [Execution](docs/assets/ui/attention-en-e08883dcfb.webp) · [Team daily report](docs/assets/ui/daily-en-623da09536.webp) · [Period analysis](docs/assets/ui/analysis-en-9470128cc3.webp) · [Task list](docs/assets/ui/tasks-en-db375fa2e4.webp) · [Weekly team report](docs/assets/ui/team-week-en-20d12db9e5.webp)

## 本地体验

在 macOS 或 Linux 上准备 Git、Python 3.12 及以上、uv、Node.js 22.12 及以上和 npm。在新的工作目录中运行以下命令。首次启动需要联网安装依赖并构建前端。

```bash
git clone https://gitee.com/interest_organization/DevFlow.git
cd DevFlow
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DISABLE_SCHEDULER=1 \
  TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo/data" ./scripts/dev.sh
```

打开[本地工作台](http://127.0.0.1:8000)，点「直接体验示例验收」。核对示例第一版的退回理由和第二版的测试证据，通过后看它如何进入团队周报。按 `Ctrl+C` 停止服务。

| 演示角色 · Demo role | 登录名 · Email | 本地演示密码 · Demo password |
| --- | --- | --- |
| 组织管理员 · Organization admin | `admin@example.local` | `Admin123!` |
| 产品团队主管 · Product lead | `manager@example.local` | `Manager123!` |
| 研发成员 · Developer | `alice@example.local` | `Member123!` |
| 跨团队成员 · Cross-team member | `bob@example.local` | `Member123!` |

## Try DevFlow

On macOS or Linux, install Git, Python 3.12+, uv, Node.js 22.12+ and npm. From a fresh directory, run the following commands to create an English demo. If you already cloned the repository, run only the last command from its root.

```bash
git clone https://github.com/OtakuLoveTravel/DevFlow.git
cd DevFlow
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DEMO_LOCALE=en-US \
  TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo-en/data" ./scripts/dev.sh
```

Open [localhost](http://127.0.0.1:8000) and choose **Try the sample review**. Read why v1 was returned, check v2’s evidence, then approve it and open the weekly report. No model key or plugin required. Stop the server with `Ctrl+C`.

## Keep your GitHub workflow

Paste a public GitHub Issue when drafting a task: use its title, description and explicitly listed acceptance criteria without replacing what you already wrote. When submitting a delivery, attach the PR and current revision for a human reviewer. This is a snapshot, not an automatic sync or merge. Private repositories can be linked manually; no GitHub token is required.

## 数据与恢复

DevFlow 使用 Vue 3、FastAPI 和 SQLite，前端与 API 由同一服务提供。演示数据只在空库初始化。**正式使用时另建数据目录并关闭演示模式。** 关闭开关不会删除已有演示账号。升级前备份数据库、附件和配置，在隔离目录验证恢复结果。

DevFlow serves its Vue 3 app and FastAPI backend together and stores data in SQLite. Demo seeding runs only on an empty database. Use a separate data directory for production and turn seeding off. Existing demo accounts remain until removed. Back up the database, attachments and configuration before upgrades, then test recovery in isolation.

## 项目资料 · Resources

- [安装、Docker 与备份 · Setup and backups](docs/getting-started.md) · [语言设置 · Languages](docs/internationalization.md)
- [使用手册 · User guides](docs/README.md) · [组织与权限 · Access](docs/organization-and-login.md) · [离职交接 · Offboarding](docs/parallel/offboarding.md)
- [产品设计提案 · Design proposal](docs/devflow-product-design.md) · [实施与验证记录 · Verification](docs/parallel/progress.md)
- [开发、Git 与 Markdown 规范 · Contributing](CONTRIBUTING.md) · [协作约定 · Agent instructions](AGENTS.md) · [许可协议 · License](LICENSE)
