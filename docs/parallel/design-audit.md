# DevFlow 产品核对与四轮评审

2026-12-16 · [设计 v1.3](../devflow-product-design.md) · [推送基线 609bdf3](https://gitee.com/interest_organization/DevFlow/commit/609bdf34303a470c0d7f232ed3506273bce53dae)

下表按工作场景标明已实现的入口、能查到的证据及验收边界。底部逐轮记录修复。评审改动在推送基线之后。文档中的试点时间、节省比例、安装支持面均需独立取证。

## 先找对入口

下表的网站入口按 2026-12-23 版本校正。后续评审和桌面端实测仍保留原测试日期及范围。[当前界面导览](../screenshots.md)

| 想做什么 | 网站 | 桌面版 |
| --- | --- | --- |
| 安排今天、查看退回或催办 | 我的任务 → 今日计划、任务通知 | 今日计划、任务通知 |
| 从会议纪要建任务、跟进交付 | 任务中心 → 批量建单、执行进度 | 批量建单、执行进度 |
| 写周报、追溯代码与交付 | 报告中心 → 个人报告、工作记录 | 报告中心 |
| 连接个人工具、授权特定任务 | 插件与订阅 → 插件与设备、任务订阅 | 连接插件、自动接力 |
| 看分工、交接、排队 | [虚拟办公室](../office-floor.md) → 选工位，或点放大镜 → 查找与记录 → 交接回放 | 虚拟办公室 |

[安装说明](../desktop.md)区分桌面窗口、网页服务和宿主插件。桌面窗口加载所连接的服务，插件通过本人授权读写。公司推广需有团队可访问的服务地址。浏览器内的插件卡片测试无法证明每个真实宿主都能展示卡片。

## 逐项核对

| 设计 | 当前能力与证据 | 验收边界 |
| --- | --- | --- |
| F01 接入 | [客户端矩阵](client-matrix.md)与[配对步骤](../agent-plugins.md)，五种安装包、设备、项目和授权 | 可安装版本、最近上报、后台执行器分开核对 |
| F02 权限交接 | [权限与离职](offboarding.md)，权限预览、接替、清理和复查 | 停用登录另有入口，真实组织仍需管理员复核 |
| F03 今日计划 | [个人工作](verification-03-04-15-personal.md)，私人速记、三项重点、延期和提醒 | 私人内容不进团队指标，跨端离线须实机检查 |
| F04 快速建单 | 快捷键、候选字段、相似项与草稿，[桌面检查](review-desktop.md) | 由本人核对后保存，十秒目标待计时 |
| F05 消息 | [任务通知](verification-03-04.md)，按任务汇总、稍后提醒、回到交付 | 已读与验收分开。外部渠道需单独验收 |
| F06 工作记录 | [任务与提交](verification-03-04.md)，确定关联及人工核对 | 缺少明确任务号时不能直接作为验收依据，外部 CI 需联调 |
| F07 报告 | 个人、团队、历史快照和[交付证据](verification-03-04.md)，文档、表格与演示文稿 | 送验与通过独立；历史快照保留当时口径 |
| F08 材料 | [文件与摘录](verification-06.md)、[图像与语音](verification-recognition.md)，逐行选择、分工和依赖 | 识别受本机依赖和音质影响，中文转写有误识别，需人工核对 |
| F09 规则与计划 | [提醒、规则试算、看板与甘特](verification-03-04.md) | 后台调度关闭时不能据此验收定时触达 |
| F10 知识 | [案例、审核、引用与反馈](verification-06.md) | 仅统计明确关联，撤权后重新检查可见范围 |
| F11 执行 | [订阅状态](verification-subscription-ui.md)、[个人队列](verification-home-queues.md)，区分会话和设备 | 在线不代表已授权。费用需要真实来源 |
| F12 交接 | [Codex 真实双会话](codex-native.md)与[交接检查](verification-05-19.md)，停机、交接、送验、人工验收 | 真实演练与新版本回读分列。跨主机未提交改动仍需验证 |
| F13 分工 | [流程预演与分派](verification-06.md)，依赖、分工建议和授权核对 | 预演不派单，未确认的候选人不自动接手 |
| F14 项目风险 | [项目分析](verification-03-04.md)，延期、风险、负荷、返工和等待 | 指标需看范围、日期和样本量，零样本与零值区分 |
| F15 上手和手机 | [首单与移动入口](verification-03-04-15-personal.md)，同源链接、私有草稿 | 窄屏浏览器通过不等于手机相机、麦克风和断网实机通过 |
| F16 运维 | [隔离试恢复](verification-02-16-17.md)、[Windows 与 Mac](../desktop.md) | 试恢复不会替换线上库。镜像发布、客户网络、签名及 Windows 实机待验 |
| F17 推广 | [体验与诊断](verification-02-16-17.md)，示例、帮助和[入门](../getting-started.md) | 无真实新团队上手与留存样本 |
| F18 开放平台 | [兼容测试](verification-18.md)、[CodeBuddy 验证](verification-codebuddy.md) | Claude Desktop、CodeBuddy 图形侧栏和 Cursor 未做完整真人接力。Cursor 为试验接入 |
| F19 办公室 | [分布图](../office-floor.md)、[动画与回放](verification-05-19.md)、[负载记录](office-load.md) | 展示上报事件，缺信号标未知。无任务不能推断实际出勤 |
| F20 编排 | [模板与试排](verification-06.md)，按角色、依赖、并行、汇合及人工关口执行 | 七类模板仅作起点，岗位不能授予额外权限，复杂多团队仍需演练 |

## 验收尺度

设计第 3、5、6 节要求从可见任务回到责任人、执行证据与下一步。查阅、建草稿、领取、送验、验收按各自权限核对。旧会话、已过期授权和已完成交付分别验证。页面风格按任务是否突出、操作是否重复、提示是否说清下一步、窄屏是否遮挡来检查。

历史办公室压测用 10 名模拟成员、30 个会话、5 个主管视图。默认分布图和动画工位可见更新 P95 分别为 5.257 秒和 4.921 秒。停报至未知 P95 为 91.646 秒。该次测量不含外网与真人识别耗时。

设计第 7 节的普通建单 10 秒、首次成功 5 分钟、新团队 15 分钟、日常维护和周报各 3 分钟、自动记录覆盖 70%、周活 80%、管理周报耗时下降 60% 和催问下降 50%，均需四周试点及对照基线。当前不能标记为全部达标。

## 四轮问题与复验

| 轮次 | 需求评审 | 测试评审 | 产品评审 | 管理评审 |
| --- | --- | --- | --- | --- |
| 1　个人工作和指标 | 查重打开新页导致草稿丢失，改成[页内核对](../../frontend/src/components/SimilarTaskPreview.vue) | 登出前检查未保存内容。取消保留原文，确认只注销一次 | [个人工作台](../../frontend/src/components/DesktopHome.vue)在分页前按截止日排序，逾期和今天有文字标记 | 按期率包含已逾期未完成项。10 单到期、1 单按时通过时显示 10%，无样本单列 |
| 2　订阅和本机软件 | 撤销后刷新上下两处状态，核对失败隐藏派发 | Mac、Windows 断线重连用同站业务地址恢复任务上下文，排除配对和授权请求 | 「如何开始接力」展开首次使用，明确连接、选任务和查权限 | 区分已领取和已有进展。旧租约和停报不能计入执行中 |
| 3　流程和角色 | 已终止分支可查任务详情，草稿不可执行 | 只读账号直接查阅通知对应任务或交付版本，隐藏写操作 | 翻页后不展示或操作上一页任务，改筛选前保护未提交操作 | [办公室下一步](../../frontend/src/officeNext.ts)区分依赖等待、可接手和负责人。隐藏依赖不暴露信息 |
| 4　回归与首屏 | 普通设备交接期间显示等待停机或等待接手，避免再次指定设备 | 复现并修正历史日报返回时触发当期自动保存。完整历史链接优先 | [六页帮助](../../frontend/src/components/FeatureWorkspace.vue)放到操作区之后，默认收起，保留必要的停机提示 | 上游返工触发的旧交付优先标为待复核，历史回放仍显示当时的事件 |

## 2026-12-16 复测结果

| 验证 | 结果与范围 |
| --- | --- |
| 前端 | 生产构建成功，102 个文件共 682 项通过 |
| 后端 | 全量运行 1,669 项通过，21 项按环境跳过。普通设备交接等最后改动后复跑相关 188 项通过，两批有交集，不能相加 |
| 独立环境 | 跳过项分开跑，插件安装与配对 14 项、浏览器 3 项、语音与图像 4 项通过 |
| 页面 | 浏览器覆盖 320、390、700、820、1060 和 1280 像素等宽度，检查页内导航、帮助展开及中英文。管理员首次联测有一次导航等待超时，单项与三项整组重跑通过，未能复现原因 |
| 桌面 1.1.5 | Swift 重连 22 项，Windows 客户端策略 312 项。Mac 压缩包已解压验签，Windows x64 和 ARM64 通过下载与校验。未在 Windows 实机或实际断网下复验 |

## 复测入口

- [浏览器场景](../../backend/tests/workspace_browser.cjs)使用隔离示例库，覆盖导航、首次接力、工作记录、个人报告、材料分享与撤销、无效试排链接、翻页、注销和下载。桌面布局通过模拟客户端标识检查，不能代替 WebView 宿主测试。
- [按期统计](../../backend/tests/test_due_period_rate.py)、[办公室依赖](../../backend/tests/test_office_next.py)、[交接](../../backend/tests/test_handoff.py)、[接力](../../backend/tests/test_codex_relay.py)检查服务状态。前端可从 [报告筛选](../../frontend/tests/daily-reports.test.ts)、[通知](../../frontend/tests/inbox-viewer.test.ts)、[分页](../../frontend/tests/execution-page.test.ts)和[接力进度](../../frontend/tests/relay-progress.test.ts)追溯。
- [macOS 地址恢复](../../desktop/macos/tests/RouteTests.swift)与 [Windows 客户端策略](../../desktop/windows/tests/Program.cs)使用测试地址。安装、启用、设备在线与授权执行分别验收。

在安装项目依赖后从仓库根目录执行。最后一项要求 Chrome、Playwright、Node 和本地构建的双架构 Windows 包。

```bash
(cd frontend && npm run build && npm test)
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests
DEVFLOW_PLUGIN_BROWSER=1 DEVFLOW_TEST_WINDOWS_PACKAGES=1 PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src NODE_PATH="$(npm root -g)/@playwright/cli/node_modules" .venv/bin/python -m pytest -q backend/tests/test_plugin_browser.py
```
