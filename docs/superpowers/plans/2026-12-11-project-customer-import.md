# 项目客户与真实数据迁入 Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development. 用户授权自主执行，不等待额外设计确认。

**Goal:** 补齐项目Git、客户分支、本人目录与无邮箱账号，备份并以原Excel完整替换旧业务数据。

**Architecture:** 现有FastAPI/Vue/SQLite模块化扩展；只读解析→预览→独立暂存卷→对账→切换。

**Tech Stack:** Python、SQLAlchemy、Alembic、openpyxl只读解析、Vue3。

**Spec:** docs/superpowers/specs/2026-12-11-project-customer-import-design.md。

## Global Constraints

- 在master原位工作，不提交/推送，不覆盖其他任务改动；真实Excel、原始行、账户临时口令和卷不提交Git。
- 来源844记录，843有效；不造邮箱、Git地址、分支、本地路径、实际工时、缺失验收日期。
- 先备份再切换；不触发真实邮件或模型。维护管理员及连接配置保留。
- 所有新关系与身份策略提供迁移；授权与MCP不能旁路。

## Review Focus

源链接/图片不是显示字符串；多人员不能丢；同客户多仓库不能共用一条错误分支；个人目录隔离；改绑邮箱不能直接改验证标志；空白记录不能生成假任务；重跑不能重复；失败不得清空活动卷。

## Tasks

- [x] 主Agent：共享模型、迁移、项目客户/工作区API与任务/MCP/报表接入，先RED测试再实现。
- [x] 身份Agent：账号登录、无邮箱账号、首次改密码、邮箱绑定及验证码兼容，先RED再GREEN。
- [x] 导入Agent：源Excel解析、原始行/链接/图片保留、人员项目关系、幂等预览与导入服务，先RED再GREEN。
- [x] 前端Agent：项目客户/分支、个人目录、邮箱/密码、客户筛选与来源明细、导入预览操作，测试并构建。
- [x] 主Agent：旧卷备份、暂存卷真实导入、逐项对账、独立审查、切换与本地启动/浏览器/MCP验证。

## 最终调整

根据后续用户指令，将指定源人员配置为管理员，并通过初始邮箱接口录入指定未验证邮箱；客户、分支和个人目录的新增/编辑统一使用弹窗。实际运行验收见 [真实台账迁入](../../data-import.md)。
