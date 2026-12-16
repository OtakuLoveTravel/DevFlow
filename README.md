# DevFlow

[简体中文](README.zh-CN.md) · [English](README.en.md) · [本地体验](#本地体验) · [Try DevFlow](#try-devflow) · [MulanPSL-2.0](LICENSE)

**DevFlow 是面向个人和小团队的自托管研发协作平台。** 从今天要做的事到本周交付的成果，团队用同一份任务记录安排工作、交接进度、核对测试结果并生成报告。你可以独立使用，也可以授权 AI 智能体参与执行，由人验收。

**DevFlow is a self-hosted workspace for developers and small teams.** Plan your day, hand off work, review test results and build weekly reports from the same task history. Work on your own or let authorized AI agents take on tasks while people review each delivery.

[90 秒模拟演示 · 90-second simulated demo](docs/parallel/devflow-demo.webm) · [界面导览](README.zh-CN.md#界面导览) · [Product tour](README.en.md#product-tour)

![虚拟办公室中的团队任务与交接 · Team tasks and handoffs in the virtual office](docs/parallel/office-scene.png)

## 从一张工单到一份周报

客户反馈导出的表格列顺序有误。支持人员把工单关联到缺陷，研发把修复列为今日重点。测试人员接手时，可以直接核对修改说明和回归记录。到了周五，负责人从周报点回这张任务，就能查到交付了哪一版、谁做了验收。

| 你想知道什么 | 从哪里看 |
| --- | --- |
| 今天先做哪三件事？ | 在「今日计划」选出重点、记下临时想法，在「收件箱与规则」处理待办。 |
| 哪一步需要我协调？ | 在「虚拟办公室」查看谁在执行、哪些任务还没人接、哪些交付在等验收。 |
| 换人或换工具后怎么继续？ | 在「执行与交接」查看执行记录和交接材料，核对已完成的步骤与剩余工作。 |
| 本周的成果有何依据？ | 从「报告中心」按项目查看成果与阻塞，回到任务核对交付版本和测试记录。 |

## From a support ticket to a weekly report

A customer reports that the columns in an export are out of order. Support links the ticket to a bug. A developer adds the fix to today’s priorities. The reviewer checks the change notes and regression results. On Friday, the team lead can open the task from the weekly report to see which revision passed review.

- **Plan your day.** Pick three priorities, capture notes and check your inbox for requests.
- **Coordinate the team.** See active work, unclaimed tasks and pending reviews in the virtual office.
- **Hand off work.** Use execution records and handoff notes to pick up where a teammate or agent left off.
- **Report progress.** Trace a summary back to its tasks and export weekly or monthly reports to Word or Excel.

## AI 协作与人工验收 · Working with AI

手动建单、协作与报告无需配置模型。通过 MCP 接入客户端后，智能体可在授权范围内查询任务。自主执行还需配置工作区并明确授权。验收人可以通过或退回交付，重新送验后仍能查阅上一版。

You can manage tasks and write reports without a model. Connected MCP clients can read tasks within their permissions. Autonomous execution requires a configured workspace and explicit approval. Reviewers can accept a delivery or request changes without losing earlier revisions.

[客户端支持范围 · Client matrix](docs/parallel/client-matrix.md) · [Codex 双会话交接实测 · Codex handoff test](docs/parallel/codex-native.md) · [MCP](docs/mcp-contract.md)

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

## 数据与恢复

DevFlow 使用 Vue 3、FastAPI 和 SQLite，适合单个组织自托管。升级前备份数据卷和配置，恢复前先在隔离目录试恢复。演示库与正式库请分开存放。

DevFlow serves the Vue 3 app and its FastAPI backend from one process and stores data in SQLite. Back up the data volume and configuration before upgrading. Test restores in an isolated directory.

[安装与备份 · Setup and backups](docs/getting-started.md) · [组织与登录](docs/organization-and-login.md) · [语言设置](docs/internationalization.md)

## 项目资料 · Project resources

- [使用手册 · User guides](docs/README.md) · [团队试用 · Team pilot](docs/parallel/pilot.md)
- [产品设计提案 · Product proposal](docs/devflow-product-design.md) · [实现与验收记录 · Implementation and test records](docs/parallel/progress.md)
- [开发、Git 与 Markdown 规范 · Contributing](CONTRIBUTING.md) · [编程助手协作约定 · Agent instructions](AGENTS.md)
