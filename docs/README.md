# DevFlow 文档

项目说明与截图 · [简体中文](../README.zh-CN.md) · [English](../README.en.md)

[项目首页](../README.md) · [界面截图](screenshots.md) · [安装与备份](getting-started.md) · [参与开发](../CONTRIBUTING.md)

[语言设置、英文演示与升级](internationalization.md) · [团队操作手册（PDF）](DevFlow团队操作手册.pdf) · [可编辑手册（Word）](DevFlow团队操作手册.docx)

## 按角色查看系统

[第一次使用 DevFlow](first-use.md) 从空白项目走到个人交付，附四轮操作示例、GitHub 学习路线和可复跑的浏览器检查。

[个人工作台与任务续接](personal-workflow.md) 说明如何补录已经做完的工作、本人认领和送验、从需求交到运维，以及任务受阻时如何继续下一项。

[一人公司产品设计与分阶段开发计划](opc-product-design.md)（[可编辑 Word](DevFlow-一人公司模式产品设计与分阶段开发计划-v1.0.docx)）为评审提案，说明 AI 总经理如何编排岗位、请求本人决策和汇总交付，以及如何保留团队模式。

[P0 团队模式回归基线](opc-team-baseline.md) 提供单人、双人团队和旧订阅的隔离测试，以及各阶段需要保留的行为。

[一人公司空间与团队兼容](opc-spaces.md) 说明试点资格、专用项目和团队的创建、归档、迁移与恢复。

[一人公司与团队的数据访问边界](opc-scope.md) 列出原网页、插件凭据、文件关联、混合批次和历史重试的权限规则。

[团队查询、报告和导出隔离复验](opc-query-verification.md) 提供同名资料的前后对照、缓存撤权验证和脱敏通知样例。

[双模式入口与标签页切换](opc-navigation.md) 记录试点设置、首次创建、归档只读、中英文窄屏和双标签页复验步骤。

[P0 阶段验收记录](opc-p0-acceptance.md)与[可编辑验收报告](DevFlow-一人公司P0阶段验收报告.docx)列出团队兼容、文件隔离、恢复演练的实测结果与放行条件。

[P1 手动办理与本人终验](opc-p1.md)和[阶段报告](DevFlow-一人公司P1阶段验收报告.docx)说明如何从目标建立一张主单，逐项核对并只退回受影响的文件。

[P2 总经理按计划执行](opc-p2.md)说明规划、授权、设备占用、回执查证和手动路径，附[实机时间线](opc-evidence/p2-run.json)与[实机验收报告](DevFlow-一人公司P2实机验收报告.docx)。

[P3 决策与执行控制](opc-p3.md)说明本人如何核对分歧、判断影响范围并保留团队原流程。

[AI 总经理专项核查](opc-semantic-checks.md)说明怎样从客户原话补充核查项、处理模型断线和审阅待判断片段。可对照[原十单本地规则结果](opc-special.md)查看复核员如何发现漏项并退回返工。

| 使用者 | 建议从这里开始 | 可以对照的界面 |
| --- | --- | --- |
| 成员 | 在[今日计划](../README.zh-CN.md#安排今天)标记重点，从通知进入任务 | [今日计划](assets/first-use/today.png) · [任务通知](assets/ui/inbox-7ba6faa326.webp) |
| 团队主管 | 在[虚拟办公室](office-floor.md)定位阻塞，从工位回看送验版本 | [全景](assets/ui/office-scene-953b7e1fdf.webp) · [工位队列](assets/ui/office-drawer-6c9c3fb747.webp) · [交接](assets/ui/office-replay-c7f9427f9e.webp) |
| 项目负责人 | 对照[项目授权](organization-and-login.md)与[团队休假](calendar-and-leave.md)安排排期 | [项目](assets/ui/projects-67b50185ee.webp) · [计划与甘特](assets/ui/timeline-3fa51f7a7d.webp) |
| 执行人与验收人 | 在[任务订阅](agent-subscription.md)看执行条件，按交付版本人工验收 | [订阅](assets/ui/subscription-26e4d06b34.webp) · [执行进度](assets/ui/attention-42b6f6b102.webp) |
| 运维与管理人员 | 维护[部署配置](getting-started.md)、[办公室环境](office-floor.md#部署城市与天气)和[备份恢复](deploy-105.md) | [客户、分支和实施](screenshots.md#客户分支和实施) · [试恢复](assets/ui/backup-restore-d35fc6fd44.webp) |

## 快速找到要做的事

- 在[任务中心和我的任务](member-task-authoring.md)按日期筛选，或从已完成任务派发测试工单。
- [查看节假日、登记和撤销团队休假](calendar-and-leave.md)。
- [按本人账号授权插件和查找平台操作](plugin-frontend-actions.md)。
- [成员与任务操作验收记录](parallel/verification-member-ux.md)和[当前页面截图及演示范围](screenshots.md)。
- 日常工作可先读[六页操作图解（Word）](DevFlow-日常工作与自动接力指南-v1.1.5.docx)和[桌面版安装与常见问题](desktop.md)。
- 在智能体里办事请看[插件接入](agent-plugins.md)、[一次授权与逐步确认的实测](parallel/codex-native.md)。
- 主管可看[虚拟办公室使用说明](office-floor.md)和[权限与离职交接](parallel/offboarding.md)。
- 核对哪些已实现、哪些还待实机验证，请看[按 F01～F20 核对设计](parallel/design-audit.md)。

## 产品设计与开发计划

- [并行开发任务书、启动提示词](parallel/README.md)与[实现及评审记录](parallel/progress.md)。

- [DevFlow 产品设计文档](devflow-product-design.md)区分已有能力、在研实现与目标体验，列出 20 项功能及智能体接入规则。
- [分阶段开发与验收计划](superpowers/plans/2026-12-16-devflow-product-roadmap.md)列出阶段依赖、工作包、回退方式和四类客户端验收单。规划项不代表已发布。
- [早期虚拟办公室动画原型](prototypes/virtual-team.html)用合成事件演示多任务排队、送件后接下一单、队列清空后摸鱼和新单唤醒。

## 从日常工作开始

- [虚拟办公室与工位分布](office-floor.md)说明账号归座、部门筛选、交接回放和部署城市设置。[查看本次验证范围](parallel/recheck19.md#2026-12-23-工位与场景复核)。

| 想做的事 | 阅读入口 |
| --- | --- |
| 设置只读成员、停用登录、授权项目和选择发件人 | [团队、项目和登录权限](organization-and-login.md) |
| 建立项目，搞清谁派发、谁执行、谁验收 | [角色和流程](small-team-workflow.md) · [任务创建及协作](member-task-authoring.md) |
| 为需求、工单、缺陷、开发或文件工作准备材料 | [任务类型和交付](member-task-authoring.md#五类任务关联与交付) · [任务附件](task-attachments.md) |
| 识别优先级、按时间排序、暂停、恢复或终止任务 | [任务操作与闭环](task-closure-quick-actions.md) |
| 汇总本期成果、未完成原因和下期计划 | [个人与团队报告、邮件订阅](weekly-mail-and-manual-refresh.md) |
| 使用助手、控制 AI 可以执行哪些工作 | [客户与材料范围](assistant-customer.md) · [AI 执行确认](task-ai-confirmation.md) |
| 让客户端定期领取我的授权任务 | [个人任务订阅](agent-subscription.md) · [执行器操作](codex-runner-operations.md) · [MCP 接口契约](mcp-contract.md) |
| 在 Codex、Claude Desktop 和 CodeBuddy 中处理任务 | [安装与使用](agent-plugins.md) · [验签](plugin-signing.md) · [设备派单](device-dispatch.md) · [侧栏](codebuddy-sidebar.md) · [OAuth](agent-oauth.md) · [联通验证](plugin-e2e.md) · [插件与远程部署提案](agent-workbench-design.md) · [交互原型](prototypes/agent-workbench.html) |

## 技术和维护

- [安装、初始化与恢复](getting-started.md)介绍源码体验、正式运行、环境变量和隔离测试。
- [单容器维护与回退](deploy-105.md)说明升级前备份、数据库迁移和部署后验证。
- [架构与代码结构](architecture.md)记录基础设计。[小团队验收](small-team-acceptance.md)说明本轮流程、测试范围和边界。

早期的[实施接口](development-contract.md)、[初版验收](acceptance.md)和 `superpowers/plans/` 记录当时的设计或验证情况。安装和操作请以上述现行指南、代码和迁移为准。
