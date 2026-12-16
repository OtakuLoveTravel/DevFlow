# DevFlow

[简体中文](README.zh-CN.md) · [English](README.en.md) · [本地体验](#本地体验) · [Try DevFlow](#try-devflow) · [MulanPSL-2.0](LICENSE)

**DevFlow 是面向个人和小团队的自托管研发协作平台，把每日计划、项目管理和 AI 智能体的执行记录放在同一个工作台里。**

早上，你从待办中选出今天最重要的三件事。白天，你可以自己处理，也可以把其中一项交给同事或获授权的 AI 智能体。项目负责人在虚拟办公室里看到谁正在做、谁在等材料、哪项交付需要验收。到周五，团队直接从任务记录生成周报，点开一项成果就能追溯到修改说明、测试结果和验收意见。

**DevFlow is a self-hosted workspace for developers and small teams.** Plan your day, coordinate teammates and authorized AI agents in a virtual office, and trace each item in a weekly report back to the work submitted and the person who reviewed it.

[90 秒模拟演示 · 90-second simulated demo](docs/parallel/devflow-demo.webm) · [界面导览](README.zh-CN.md#界面导览) · [Product tour](README.en.md#product-tour)

[个人计划](#一个人怎么用) · [团队交付](#小团队如何交付一项需求) · [AI 接力](#ai-能参与哪些工作) · [报告与风险](#周报里的成果从哪里来) · [English overview](#how-devflow-works)

![虚拟办公室中的团队任务与交接 · Team tasks and handoffs in the virtual office](docs/assets/tour/office-scene.png)

## 一个人怎么用

假设你今天要修复导出问题、评审同事的改动，还要等客户发来一份样表。三件事的下一步不同，可以这样安排。

| 手上的事 | 在 DevFlow 里怎么做 | 接下来会发生什么 |
| --- | --- | --- |
| 修复导出问题 | 在「我的任务 → 今日计划」标星，排到第一位 | 每天最多选三项重点，个人排序不会改变团队优先级 |
| 评审同事的改动 | 在「我的任务 → 任务通知」筛选待验收，打开交付版本 | 核对结果后通过，或写清还缺什么并退回 |
| 等客户发样表 | 记下等待对象，设定提醒或延后处理 | 页面打开时可看到提醒，个人安排不会修改项目截止日 |
| 临时想到一个改进 | 先写私人速记，需要协作时再预览并转成任务草稿 | 私人速记不会进入团队报告，草稿由你核对后再发布 |

如果你只是想安排一天的工作，到这里就可以开始使用了。个人计划、规则识别建单和常规报告都能在没有模型的情况下运行。

## 小团队如何交付一项需求

以客户反馈的“导出表格列顺序错误”为例。产品、研发和测试关注的问题各不相同，大家可以围绕同一张工单和关联缺陷协作。

### 1. 把客户反馈变成可验收的任务

支持人员保留原始工单和样例文件。产品经理可以请智能助手整理待办，也可以在「任务中心 → 批量建单」粘贴会议纪要，每行写一件事。提取候选后，逐条核对项目、负责人和日期，再保存草稿。只有一条反馈时，也可以直接快速建单。

例如，可以把验收标准写成这样。

> 普通导出和批量导出都要按页面顺序生成“客户名称、订单号、金额”三列。送验时附两份脱敏样表和回归结果。这样，研发知道要交付什么，测试也能判断什么时候算完成。

### 2. 分配责任，检查排期

在「任务中心」指定执行人、协作者和验收人，关联原工单。项目负责人打开「计划与甘特」，展开项目，检查修复、回归和发布时间是否冲突。遇到样表缺失，执行人可以记录阻塞原因，让负责人知道该找谁协调。

![按项目展开任务，检查排期和进度](docs/assets/tour/timeline.png)

### 3. 在虚拟办公室找到需要协调的事

甘特图回答“原计划什么时候做”，虚拟办公室回答“现在轮到谁了”。按任务号查看成员正在处理和排队的工作，区分等待认领、执行中和等待验收。打开任务查看最近上报的步骤，回放交接时可以看清工作从谁手里转给了谁。

例如，研发已经递交了修复，测试还没收到批量样表。此时负责人要协调的是补交材料。办公室展示任务事件和公开上报的进度，不展示成员屏幕、私人速记或智能体的完整对话。

[查看成员工作队列](docs/assets/tour/office-drawer.png) · [查看交接回放](docs/assets/tour/office-replay.png) · [查看成员列表](docs/assets/tour/office-members.png)

### 4. 保留每次送验的结果

第一版只通过了普通导出。验收人可以把批量导出的失败样例附在退回说明里。第二版送验时，测试人员能对照上一版检查修复范围。通过验收后，支持人员可沿关联关系回到原工单，向客户说明修复结果。

![任务中心中的执行人、优先级、任务状态与可用操作](docs/assets/tour/tasks.png)

![演示任务的步骤回放，展示第一版送验、退回和第二版送验](docs/assets/tour/office-steps.png)

### 5. 把这次经验留给下一次

在「查解决办法」把复现条件、适用版本、解决步骤和来源整理成案例，送审后供有权限的成员检索。对于反复出现的协作过程，可以在「安排流程」配置岗位和步骤，先预演交接顺序，再决定如何使用模板。

例如，把“支持补齐样例 → 研发修复 → 测试回归 → 支持回复”做成模板。下次接到类似工单，就能先检查每一步有没有人负责、需要哪些材料。**预演不会替团队执行这些步骤。**

[查看流程设计示例](docs/assets/tour/office-design-case.png) · [材料、案例与流程验证记录](docs/parallel/result-06.md)

## AI 能参与哪些工作

DevFlow 负责记录任务、授权、进度和交付结果。连接的 AI 客户端负责理解请求，在获准的工作区内执行具体工作。你可以从查询开始，按需要开放更多操作。

| 使用方式 | 可以这样向智能体提出请求 | 人需要做什么 |
| --- | --- | --- |
| 查询与整理 | “看一下本周待验收的任务，列出等待最久的三项，附上链接。” | 完成客户端配对，限定可访问的项目 |
| 准备草稿 | “把纪要拆成研发和测试两项草稿，负责人不明确就留空。” | 核对任务、负责人和验收标准，决定是否发布 |
| 执行与送验 | “按任务要求修复导出顺序，运行回归测试，提交修改说明和测试结果。” | 明确授予执行权限，配置工作区，最后检查交付 |
| 切换会话或设备 | “先查上次执行到哪一步，列出未完成项，暂时不要启动。” | 确认原执行端停止，核对接手环境并批准接续 |

### 一次实际跑过的 Codex 接力

仓库保留了一次在独立演示库完成的[双会话验收记录](docs/parallel/codex-native.md)。这次演练执行的是已有回归测试，没有向远端写入代码。

1. 操作者在网页确认开始，会话 A 领取任务，检查基线。
2. A 保存交接信息并确认停止。会话 B 核对项目、Git 提交和工作区，申请接手。
3. 操作者在网页确认接续，B 获得执行权，运行回归并提交第一版结果。
4. 主管在网页验收。团队可以在虚拟办公室按任务号回看上报、交接和送验过程。

接手者需要核对的是任务目标、工作区、已完成步骤和待验证项。设备离线只说明暂时没有新上报，切换前仍要确认原端已停止，避免两个执行端同时修改同一份代码。

### 选择接入方式

| 入口 | 适合的用法 | 当前边界 |
| --- | --- | --- |
| Web 工作台 | 建单、分派、查看进度、验收和报告 | 可独立使用，无需安装 AI 插件 |
| Codex、Claude Desktop | 在对话中查询任务、准备草稿或处理授权工作 | 可申请的权限取决于配对配置，双会话实测见上文 |
| CodeBuddy IDE、CodeBuddy Code CLI | 在编辑器或命令行中处理任务 | 两者分别安装，图形组件支持情况需单独核对 |
| Cursor | 试用 MCP 查询和可选草稿 | 实验性接入，暂不支持派发与对话执行 |
| 智能订阅客户端 | 在已配置的工作区检查分配给自己的任务 | 只有明确授权且满足执行条件的任务才可自动领取和送验 |

MCP 是 AI 客户端调用 DevFlow 工具的接口。配对后仍受成员身份、项目范围和操作权限约束。自动送验后由人决定是否通过，交付本身不会触发合并或部署。

[插件安装与配对](docs/agent-plugins.md) · [各客户端实测范围](docs/parallel/client-matrix.md) · [智能订阅配置](docs/agent-subscription.md) · [MCP 接口](docs/mcp-contract.md)

## 周报里的成果从哪里来

在「报告中心 → 工作记录 → 任务与提交」接入仓库事件后，系统按明确的任务号关联 Git 提交。遇到多个任务号，可以人工核对归属。没有匹配到任务的记录不会直接计入证据报告。没有接入仓库时，成员仍可以手工记录工作和提交交付材料。

日报、周报和月报统一在「报告中心」的个人报告或团队报告中查看。「工作记录」里的风险简报和证据导出按项目组织。

「智能订阅 → 插件与设备」用于安装插件、核对设备和管理外部系统订阅。换设备继续同一任务时，打开「任务中心 → 执行进度」，核对原设备的停止状态、分支、提交和测试记录。「只看需关注的任务」会筛出阻塞、暂停、退回、待交接或执行需要处理的任务。

| 看到的记录 | 可以确认什么 | 还要检查什么 |
| --- | --- | --- |
| 有 Git 提交 | 有代码变更与任务关联 | 测试是否完成，结果是否已送验 |
| 已送验 | 执行人已提交一个版本 | 验收人是否通过，是否要求修改 |
| 已验收 | 验收人已确认该版本 | 是否发布上线要另查发布记录 |

**个人回顾**可以查看本人执行、共同执行或有有效工作记录的任务。只负责派发或验收的工作不会算作本人执行成果。**团队周会**可以先看风险简报里的阻塞、逾期、等待验收和容量问题，再按项目展开证据报告，核对提交、测试与交付记录。

在「报告中心」按日、周、月回顾工作。周报按北京时间周一至周日统计，周报和月报可导出 Word 正文或 Excel 明细。配置邮件服务并验证邮箱后，可订阅周期报告。

![团队周报按项目展示成果、未完成原因和后续计划](docs/assets/tour/team-week.png)

[开发活动与风险验证范围](docs/parallel/result-04.md) · [报告历史与邮件订阅](docs/weekly-mail-and-manual-refresh.md)

## How DevFlow works

DevFlow brings personal planning, project coordination and AI-assisted development into one self-hosted workspace. A task connects the original request to the people responsible, the work they submit and the decision a reviewer makes. Those records also feed personal and team reports.

### Start with your own day

Pin up to three priorities in **Today’s plan** without changing the team’s priorities. Record who you are waiting for, defer an item or set a reminder while the page is open. Private notes stay out of team reports. When an idea needs input from others, preview it as a draft before sharing it.

Use **Inbox** to separate reviews from changes requested on your own work. Preview a recurring reminder before enabling it. Planning, rule-based task capture and standard reports work without a model.

### Follow a customer issue through delivery

Suppose the columns in an exported spreadsheet appear in the wrong order.

1. **Define the result.** Support attaches a sample to the ticket. A product manager extracts action items from meeting notes, checks the proposed owners and saves drafts. The linked bug specifies that both single and batch exports must preserve the column order shown on screen.
2. **Plan the work.** Assign a developer and a reviewer. Expand the project in **Timeline** to check whether the schedule leaves time for regression testing.
3. **Find the bottleneck.** The **Virtual office** shows unclaimed, queued and active work alongside pending reviews. If testing is waiting for a batch sample, the lead can see who needs to supply it. The office uses reported task events. Private notes, screens and full agent conversations stay out of the replay.
4. **Compare revisions.** The first delivery passes the single export test but fails the batch test. The reviewer records the failing case and requests changes. Both versions remain available when the developer resubmits.
5. **Reuse the solution.** Save the reproduction steps, affected version and fix as a case for review. Preview a workflow template with roles for support, engineering and testing. A preview lets the team check the sequence before anyone starts work.

[Browse the English screenshot tour](README.en.md#product-tour) · [View a handoff replay](docs/assets/tour/office-replay-en.png) · [Explore workflow design](docs/assets/tour/office-design-case-en.png)

![Virtual office with the active tasks, queues and review status of each team member](docs/assets/tour/office-scene-en.png)

### Choose how much work to delegate

DevFlow manages permissions, task history and review. A connected AI client performs authorized work in a configured workspace. Start with a read-only request such as “List the three tasks that have waited longest for review and include links.” With draft access, ask the agent to turn meeting notes into proposed tasks and flag missing owners.

Autonomous execution requires explicit authorization. An agent can submit results for human review. Submission alone does not merge code or deploy it.

| Entry point | What to expect |
| --- | --- |
| Web app | Plan, assign, review and report without an AI client. |
| Codex and Claude Desktop | Request access to tasks, drafts and authorized work through a paired client. |
| CodeBuddy IDE and Code CLI | Install separately. Available interface components vary by client. |
| Cursor | Experimental MCP access for queries and optional drafts. Dispatch and conversational execution are unavailable. |
| Subscription client | Pick up eligible assignments in a configured workspace and submit results for review. |

In a [recorded Codex handoff test](docs/parallel/codex-native.md), session A checked the baseline, saved the handoff and confirmed it had stopped. Session B verified the project, Git revision and workspace. Once the operator approved the switch, B ran regression tests and submitted the results. A supervisor accepted the delivery in the web app. The test used demo data and made no remote code changes.

When a device goes offline, check its last reported step and confirm that execution has stopped before switching devices. See the [client matrix](docs/parallel/client-matrix.md), [plugin guide](docs/agent-plugins.md) and [MCP reference](docs/mcp-contract.md) for permissions and tested capabilities. These guides are in Chinese.

### Check what the weekly report actually proves

After a repository is connected, DevFlow uses explicit task IDs to link commits to tasks. Ambiguous matches need review. Unmatched changes stay out of evidence reports. You can also record work manually.

A commit shows that code changed. A submission identifies the revision offered for review. Acceptance records a reviewer’s decision. Check deployment records separately to establish what reached production.

Use **Work reports** to investigate overdue work, blockers, review delays and capacity issues. In **Reports**, review daily, weekly or monthly results by project. Personal reports count work you performed or contributed to. Assigning or reviewing a task alone does not count as implementing it. Weeks run Monday through Sunday in Beijing time. Export weekly and monthly reports to Word or Excel, or configure email delivery with a verified address.

## 本地体验

在 macOS 或 Linux 准备 Git、Python 3.12 及以上、uv、Node.js 22.12 及以上和 npm。在新目录运行以下命令。

```bash
git clone https://gitee.com/interest_organization/DevFlow.git
cd DevFlow
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo/data" ./scripts/dev.sh
```

首次运行会下载依赖、构建前端并初始化独立演示库。打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)，用下表的合成账号登录。按 `Ctrl+C` 停止服务。

| 角色 | 演示登录名 | 仅供本地体验的密码 |
| --- | --- | --- |
| 组织管理员 | `admin@example.local` | `Admin123!` |
| 产品团队主管 | `manager@example.local` | `Manager123!` |
| 研发成员 | `alice@example.local` | `Member123!` |
| 跨团队成员 | `bob@example.local` | `Member123!` |

先用管理员在「工作总览」点选一个到期日，再切换到「我验收」查看交付。换成研发成员登录，看看「我的工作」和个人报告的范围有何不同。演示账号只在空库中创建，演示邮箱不能投递业务邮件。

**正式使用请另建数据目录并关闭演示模式。** 关闭演示开关不会删除已经创建的演示账号。管理员初始化、Docker Compose、升级和恢复步骤见[安装指南](docs/getting-started.md)。

## Try DevFlow

For an English demo on macOS or Linux, install Git, Python 3.12+, uv, Node.js 22.12+ and npm. Run these commands in a new directory.

```bash
git clone https://gitee.com/interest_organization/DevFlow.git
cd DevFlow
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DEMO_LOCALE=en-US \
  TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo-en/data" ./scripts/dev.sh
```

Open [localhost](http://127.0.0.1:8000). Sign in as `admin@example.local` with `Admin123!` to inspect the organization, or as `alice@example.local` with `Member123!` to try the member workflow. Click **New task**, select a project and save a draft. Open **Reports** to see which tasks count toward your week.

The demo only seeds an empty database. Use a separate data directory for production and disable demo seeding. Turning it off does not remove demo users. Stop the local server with Ctrl+C.

## 部署与权限

网页和 API 由同一个服务提供，任务和附件保存在自托管环境中。基础协作无需配置 SMTP、Git 回调或 AI 客户端。可以先用演示库验证建单和验收，再按团队需要接入邮件、代码仓库和智能体。使用外部模型或客户端前，请核对它们能读取的项目和材料。

组织管理员可以管理成员和项目授权。成员离职时，关闭网页登录只完成了其中一步，还要检查任务接替、订阅和独立客户端凭据。参见[离职交接](docs/parallel/offboarding.md)和[组织权限](docs/organization-and-login.md)。

## 数据与恢复

DevFlow 使用 Vue 3、FastAPI 和 SQLite，适合单个组织自托管。升级前备份数据卷和配置，恢复前先在隔离目录试恢复。演示库与正式库请分开存放。

DevFlow serves the Vue 3 app and its FastAPI backend from one process and stores data in SQLite. Back up the data volume and configuration before upgrading. Test restores in an isolated directory.

[安装与备份 · Setup and backups](docs/getting-started.md) · [组织与登录](docs/organization-and-login.md) · [语言设置](docs/internationalization.md)

## 项目资料 · Project resources

- [使用手册 · User guides](docs/README.md) · [团队试用 · Team pilot](docs/parallel/pilot.md)
- [产品设计提案 · Product proposal](docs/devflow-product-design.md) · [实现与验收记录 · Implementation and test records](docs/parallel/progress.md)
- [开发、Git 与 Markdown 规范 · Contributing](CONTRIBUTING.md) · [编程助手协作约定 · Agent instructions](AGENTS.md)
