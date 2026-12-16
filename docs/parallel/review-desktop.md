# 个人工作台、效率工具与自动接力三轮复核

2026-12-16，按[产品设计](../devflow-product-design.md)和[接入任务书](session-01.md)复核。代码审查覆盖效率工具 01 至 05、个人工作台、桌面导航和自动接力。独立测试使用内存渲染、模拟身份和临时数据库，未操作真实账号、桌面窗口或已运行服务。

## 第一轮　操作路径和文案

| 复现步骤 | 初查结果 | 修复后 |
| --- | --- | --- |
| 自动接力页撤销运行项，让服务返回错误，点击刷新 | 错误遮住全部记录且无法恢复 | 错误跟随对应记录，刷新清除 |
| 独立接力页保持可见且列表为空，从别处发起第一项申请 | 原有单次定时器只在已有活跃记录时设置 | 空闲可见时继续查询，活动时加快，失败后退避，隐藏时停止 |
| 桌面首页选「待我验收」，点击「查看全部」 | 跳转后停在「我执行」，只读账号可见无权入口 | 将 review 传给自动化面板，跟随工作区筛选，只读时隐藏该入口 |
| 只读成员在集成页尝试安装插件 | 进入无权页，还会被要求检查新增订阅权限 | 保留设备信息，隐藏安装引导和新增订阅 |

## 第二轮　语言、布局和身份变化

- 首次修改密码尚未提交便退出，原页面级表单未清空。修复后 [App.vue](../../frontend/src/App.vue) 在身份变化时同步清空表单。未输入或读取任何真实口令。
- 接力确认多出 review 参数会令原生侧栏失去当前选中项。已检查 [macOS](../../desktop/macos/DevFlow.swift) 和 [Windows](../../desktop/windows/ClientPolicy.cs) 的选中判断，均区分接力、安装、配对和操作确认。此项仅为源码核对。
- 检查了 01 至 05 的窄容器规则、首页在 900 和 590 像素处的单列及任务行变化、接力记录在 735 像素处的折行规则。未做浏览器像素或原生窗口缩放验收。
- 中英文切换检查含真实组件渲染。保留原始任务名，切换账号后旧响应不能恢复上一个账号的列表。

## 第三轮　修复复测

修复只读引导时，新布尔属性未指定默认值导致普通成员看不到其他页面的帮助。原有 feature-guides 中英两项先失败，补上默认显示后均通过。独立新增[接力恢复测试](../../frontend/tests/desktop-relay-recovery.test.ts)和[只读安装入口测试](../../frontend/tests/desktop-viewer-guide.test.ts)，前者的撤销失败和空列表两项在修复前均已复现。复测前端 15 个文件共 66 项通过，后端 7 个文件共 84 项通过。

从仓库根目录执行以下命令，使用 Bash 或 Zsh 的括号展开。

```bash
mkdir -p .agent-tmp/quality-ui
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest -q --basetemp="$PWD/.agent-tmp/quality-ui/tests" backend/tests/test_{integration_contract,workbench,relay_review,codex_relay,plugin_workbench,plugin_pairing,office_plugin_contract}.py
(cd frontend && npm test -- tests/{automation*,desktop*,feature0[1345]*,feature-guides*,personal*,plan-list*,current-report-subscription*}.test.ts)
```

## 外部验收边界

- F01 已检查五个安装入口、配对、工作台、办公室入口和只读回退。Codex、Claude Desktop、Cursor、CodeBuddy IDE 与 Code CLI 在目标版本上的安装、更新、卡片渲染和卸载仍需各宿主实测，Cursor 保留试验标识。
- F18 已核对[开放接口约定](integration-api.md)与订阅契约。既有[容量记录](result-01.md)限合成数据和单实例 SQLite。生产持续并发、组织独立部署与恢复演练需试点验证。多组织共库未实现，PostgreSQL、多进程和对象存储属于按压测评估项。当前接口未宣布弃用，没有已结束的实际兼容窗口可供验收。
