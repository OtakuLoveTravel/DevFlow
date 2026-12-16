# DevFlow

[English](README.en.md) · [简体中文](README.zh-CN.md) · [MulanPSL-2.0](LICENSE)

[团队试用与支持](docs/parallel/pilot.md) · [90 秒模拟演示](docs/parallel/devflow-demo.webm) · [研发与验收进展](docs/parallel/progress.md)

DevFlow is a self-hosted task tracker for small teams working with AI agents. Turn a support ticket into a linked bug, assign the fix, and review each delivery with its test evidence. The same records feed personal and team reports.

![DevFlow overview with the next seven days, tasks and project progress](docs/assets/overview-en.png)

## Try DevFlow

On macOS or Linux, install Git, Python 3.12+, uv, Node.js 22.12+ and npm. Run these commands in a new directory.

```bash
git clone https://github.com/OtakuLoveTravel/DevFlow.git
cd DevFlow
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DEMO_LOCALE=en-US \
  TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo-en/data" ./scripts/dev.sh
```

Open [localhost](http://127.0.0.1:8000). Sign in as `admin@example.local` with `Admin123!` to inspect the organization, or as `alice@example.local` with `Member123!` to try the member workflow. Click **New task**, select a project and save a draft. Open **Reports** to see which tasks count toward your week.

The demo only seeds an empty database. Use a separate data directory for production and disable demo seeding. Turning it off does not remove demo users. Stop the local server with Ctrl+C.

## Working with DevFlow

- **Plan and deliver.** Assign owners, collaborators and reviewers. Track deadlines, blockers and time. Return a delivery for changes without losing earlier versions.
- **Review reports.** Generate daily, weekly and monthly reports. Export weekly and monthly reports to Word or Excel. Reporting days use Beijing time and weeks start on Monday.
- **Connect agents.** Use the optional [MCP interface](docs/mcp-contract.md) or [subscription client](docs/agent-subscription.md). Autonomous execution requires explicit authorization. A person reviews the delivery. Manual workflows work without a model or SMTP account.
- **Choose a language.** Switch between English and Simplified Chinese on the sign-in page or in the top bar. A saved account preference takes priority after sign-in. Original task text, historical evidence and custom fields stay in their original language. Some legacy exports and diagnostics still use Chinese.

The FastAPI service runs in a single process with local SQLite storage and serves the Vue 3 application. Back up your data and configuration before upgrading. See the [installation guide](docs/getting-started.md), [contributor guide](CONTRIBUTING.md) and [language notes](docs/internationalization.md) in Chinese.

## 研发任务中心

DevFlow 是一套可自行部署、支持简体中文和英语的团队协作工具。小团队可以在一个地方接收需求和工单、分派开发与缺陷、核对交付材料，再用同一批工作记录生成个人和团队报告。

**Python · FastAPI · Vue 3 · TypeScript · SQLite**　|　[本地体验](#本地体验) · [界面截图](docs/screenshots.md) · [部署与备份](docs/getting-started.md) · [使用文档](docs/README.md) · [木兰宽松许可证第 2 版](LICENSE)

![工作总览，按职责查看优先任务、未来七天的截止安排和项目风险](docs/assets/overview.png)

## 一张工单如何走到验收

例如，成员反馈「导出的列顺序不对」。支持人员建工单，附上样例和期望结果。确认是缺陷后，从工单建立关联缺陷。研发提交修改说明和验证记录，验收人复核后，支持人员回到原工单记录回复。两项工作各自有负责人和交付历史。

| 环节 | 可以做什么 |
| --- | --- |
| 建单 | 需求、工单、缺陷、开发任务和文件任务共用一套流程，各有材料提示。支持粘贴截图和上传附件 |
| 分工 | 按团队和项目授权。指定执行人、共同执行人和验收人，或留空等待认领 |
| 推进 | 更新进度、登记工时、说明阻塞原因。按项目或任务查看甘特图和里程碑 |
| 送验 | 提交成果、链接和验证记录。验收人可以通过或退回，重新送验保留上一版 |
| 复盘 | 查看个人与团队的日报、周报和月报。周报和月报可导出 Word，明细可导出 Excel |

在「任务中心」可用颜色、文字和柱数识别优先级，点击截止、创建或实际完成时间排序。每行直接列出当前可做的操作。暂停不计逾期，继续时默认从恢复当天起按原计划跨度重新排期，确认前可以调整起止日期。无需继续的任务可填写原因终止，保留历史。[查看具体操作](docs/task-closure-quick-actions.md)

## 管理团队与项目

在「团队与项目」左右拖动成员分配权限，按姓名和邮箱选发件人。项目卡片默认按创建时间倒序排列，支持一键暂停和恢复。只读成员可查看全组织业务数据，并维护本人创建的未关闭任务。

**关闭「允许登录」只限制网页登录。** 现有会话失效，任务分配、统计、订阅和独立客户端凭据仍按各自规则运行。离职交接时请一并核对项目授权和外部客户端。[查看角色与操作说明](docs/organization-and-login.md)

## 语言设置

登录页和工作区顶部可直接切换语言。登录后切换会保存到本人账号，不改变任务原文、权限、业务日期或报告统计口径。独立英文演示库启动方式见[英文快速开始](#try-devflow)。升级前请阅读[语言偏好与兼容说明](docs/internationalization.md)。

## 本地体验

在 macOS 或 Linux 准备 Git、Python 3.12 及以上、uv、Node.js 22.12 及以上和 npm。在新目录运行以下命令。

```bash
git clone https://gitee.com/interest_organization/boosting-efficiency-with-ai.git
cd boosting-efficiency-with-ai
TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo/data" ./scripts/dev.sh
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

## 每周和每月，先读总结

在「报告中心」选择个人或团队、周期与日期。报告先概括阶段成果和关键风险，再按项目列出已完成工作、未完成事项、进度、原因和下一阶段计划。点击项目可核对来源任务。

**个人周报按北京时间周一至周日统计。** 本人执行、共同执行或当周有执行记录的工作才纳入，只负责派发或验收的任务不计入。打开或刷新当期本人报告和有完整管理权限的团队报告时会自动保存，内容不变则复用原版。可在「历史快照」回看指定版本。

![团队周报，顶部是本周总结，正文按项目列出成果与未完成原因](docs/assets/team-week.png)

管理员配置 SMTP 后，在「系统设置 → 我的账号」验证本人邮箱。打开当期报告，点「订阅到邮箱」选择发送时间并保存。即使当天没有打开页面，系统也会按计划生成并发送到本人邮箱。仅查看或自动保存不会发信。可从「邮件订阅」暂停或恢复计划。[了解报告口径和订阅规则](docs/weekly-mail-and-manual-refresh.md)

## 可选的 AI 与自动执行

- **智能助手**可以基于授权材料起草任务，用户确认后再保存或发布。总览的 AI 分析按需触发。
- **任务邮件**可在发布派发、送验等环节通知相关成员。投递状态可查，结果未知时需先核对。
- **智能订阅**由个人客户端检查分配给自己的任务。仅在授权、工作区和任务说明齐备，且管理者明确确认允许 AI 自主执行时，客户端才能领取、执行并送验。最终由人验收。
- **在线 MCP** 为第三方客户端提供按成员、项目和权限范围控制的工具。接入前请阅读[客户端订阅](docs/agent-subscription.md)和[MCP 接口契约](docs/mcp-contract.md)。

未配置模型或发信邮箱时，手工建单、验收和周期报告仍可使用。核心服务使用单进程与本地 SQLite 数据卷，适合一个组织内的小团队协作。

## 数据与恢复

组织管理员在「系统设置 → 运行与备份」创建应用备份，保留最新一份。点「恢复 → 校验并试恢复」可以在隔离目录验证数据库、附件和导入原件，查看恢复后的任务和报告数量。试恢复不会切换线上数据。

在同一页面点击附件数量可查看备份时的文件名、任务、大小和上传时间。管理员可分别设置系统操作日志与未关联附件的[保留策略](docs/getting-started.md#数据保留策略)，默认永久保留。

需要保留多个时间点时，请在创建下一份前将旧备份另存到独立存储。正式恢复由管理员停服，保留原卷后切换到验证过的新卷。配置与密钥应单独保管。详见[操作步骤](docs/getting-started.md#升级和恢复)、[恢复界面](docs/screenshots.md#如何验证备份)和[容器恢复](docs/deploy-105.md#将应用备份恢复到新目录)。

## 参与项目

| 目录 | 内容 |
| --- | --- |
| [backend](backend/) | FastAPI 服务、工作流、权限、报告、数据库迁移与后端测试 |
| [frontend](frontend/) | Vue 3、Pinia、Element Plus 界面与组件测试 |
| [deploy](deploy/) | 容器构建、Compose 和环境变量示例 |
| [scripts](scripts/) · [skills](skills/) | 开发启动、恢复工具和客户端执行器 |
| [docs](docs/README.md) | 角色说明、使用指南、技术设计和验收记录 |

开发、Git 提交和 Markdown 规范见[贡献指南](CONTRIBUTING.md)。使用编程助手时请同时阅读[仓库协作约定](AGENTS.md)。本项目采用 [MulanPSL-2.0](LICENSE)。
