# DevFlow 研发任务中心

DevFlow 是一套可自行部署的中文团队协作工具。小团队可以在一个地方接收需求和工单、分派开发与缺陷、核对交付材料，再用同一批工作记录生成个人和团队报告。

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

暂停的任务不计逾期。继续时默认从恢复当天起按原计划跨度重新排期，确认前可以调整起止日期。无需继续的任务可填写原因终止，保留历史。[查看具体操作](docs/task-closure-quick-actions.md)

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

在「报告中心」选择个人或团队、周期与日期。报告先概括阶段成果和关键风险，再按项目列出已完成工作、未完成事项、进度、原因和下一阶段计划。点项目可以核对来源任务，保存快照后可回看当时版本。

![团队周报，顶部是本周总结，正文按项目列出成果与未完成原因](docs/assets/team-week.png)

在「系统设置 → 我的账号」绑定本人邮箱，到「报告中心 → 邮件订阅」选择周期和发送时间。发信需要管理员配置 SMTP。本人订阅只发到自己已验证的邮箱。[了解报告口径和订阅规则](docs/weekly-mail-and-manual-refresh.md)

## 可选的 AI 与自动执行

- **智能助手**可以基于授权材料起草任务，用户确认后再保存或发布。总览的 AI 分析按需触发。
- **任务邮件**可在发布派发、送验等环节通知相关成员。投递状态可查，结果未知时需先核对。
- **智能订阅**由个人客户端检查分配给自己的任务。仅在授权、工作区和任务说明齐备，且管理者明确确认允许 AI 自主执行时，客户端才能领取、执行并送验。最终由人验收。
- **在线 MCP** 为第三方客户端提供按成员、项目和权限范围控制的工具。接入前请阅读[客户端订阅](docs/agent-subscription.md)和[MCP 接口契约](docs/mcp-contract.md)。

未配置模型或发信邮箱时，手工建单、验收和周期报告仍可使用。核心服务使用单进程与本地 SQLite 数据卷，适合一个组织内的小团队协作。

## 数据与恢复

团队数据、附件和导入原件保存在服务端数据卷。升级前先制作应用备份，单独保存密钥和配置，在独立目录完成恢复验证。详见[备份与恢复步骤](docs/getting-started.md#升级和恢复)和[单容器升级](docs/deploy-105.md)。

## 参与项目

| 目录 | 内容 |
| --- | --- |
| [backend](backend/) | FastAPI 服务、工作流、权限、报告、数据库迁移与后端测试 |
| [frontend](frontend/) | Vue 3、Pinia、Element Plus 界面与组件测试 |
| [deploy](deploy/) | 容器构建、Compose 和环境变量示例 |
| [scripts](scripts/) · [skills](skills/) | 开发启动、恢复工具和客户端执行器 |
| [docs](docs/README.md) | 角色说明、使用指南、技术设计和验收记录 |

开发、Git 提交和 Markdown 规范见[贡献指南](CONTRIBUTING.md)。使用编程助手时请同时阅读[仓库协作约定](AGENTS.md)。本项目采用 [MulanPSL-2.0](LICENSE)。
