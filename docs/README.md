# DevFlow 文档

项目说明与截图 · [简体中文](../README.zh-CN.md) · [English](../README.en.md)

[项目首页](../README.md) · [界面截图](screenshots.md) · [安装与备份](getting-started.md) · [参与开发](../CONTRIBUTING.md)

[语言设置、英文演示与升级](internationalization.md)

## 从日常工作开始

| 想做的事 | 阅读入口 |
| --- | --- |
| 设置只读成员、停用登录、授权项目和选择发件人 | [团队、项目和登录权限](organization-and-login.md) |
| 建立项目，搞清谁派发、谁执行、谁验收 | [角色和流程](small-team-workflow.md) · [任务创建及协作](member-task-authoring.md) |
| 为需求、工单、缺陷、开发或文件工作准备材料 | [任务类型和交付](member-task-authoring.md#五类任务关联与交付) · [任务附件](task-attachments.md) |
| 识别优先级、按时间排序、暂停、恢复或终止任务 | [任务操作与闭环](task-closure-quick-actions.md) |
| 汇总本期成果、未完成原因和下期计划 | [个人与团队报告、邮件订阅](weekly-mail-and-manual-refresh.md) |
| 使用助手、控制 AI 可以执行哪些工作 | [客户与材料范围](assistant-customer.md) · [AI 执行确认](task-ai-confirmation.md) |
| 让客户端定期领取我的授权任务 | [个人智能订阅](agent-subscription.md) · [执行器操作](codex-runner-operations.md) · [MCP 接口契约](mcp-contract.md) |
| 在 Codex、Claude Desktop 和 CodeBuddy 中处理任务 | [安装与使用](agent-plugins.md) · [验签](plugin-signing.md) · [设备派单](device-dispatch.md) · [侧栏](codebuddy-sidebar.md) · [OAuth](agent-oauth.md) · [联通验证](plugin-e2e.md) · [插件与远程部署提案](agent-workbench-design.md) · [交互原型](prototypes/agent-workbench.html) |

## 技术和维护

- [安装、初始化与恢复](getting-started.md)介绍源码体验、正式运行、环境变量和隔离测试。
- [单容器维护与回退](deploy-105.md)说明升级前备份、数据库迁移和部署后验证。
- [架构与代码结构](architecture.md)记录基础设计。[小团队验收](small-team-acceptance.md)说明本轮流程、测试范围和边界。

早期的[实施接口](development-contract.md)、[初版验收](acceptance.md)和 `superpowers/plans/` 记录当时的设计或验证情况。安装和操作请以上述现行指南、代码和迁移为准。
