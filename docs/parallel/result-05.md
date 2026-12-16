# 05 执行与交接验收记录

[使用与回退](contract-05.md) · [任务书](session-05.md) · [模板预演](contract-06.md)

## 实现和边界

| 工作包 | 本轮交付 | 验证和保留项 |
| --- | --- | --- |
| F11 | 本人状态、设备筛选、定向排队、取消与重试、心跳时间、失败码、执行端实报费用、原任务详情链接。复用已有交互确认、订阅、送验与验收 | 初始三文件复测 28 项通过。设备在线、持有租约、活跃工作信号分别展示。无外部计费或真实客户端验证 |
| F12 | 证据快照、写入冻结、停机同步回执、原子接收、旧端拒写、历史 ready 版本漂移复核及终止、技能和只读 Git 检查 | test_handoff 和主控 test_handoff_web_guard 覆盖旧版本、两端抢领、脏目录、未推送、断网、撤权和普通 Web 写入。仅合成环境。无法核实远程推送或停机时转人工 |
| F13 | 建议拆解保存为可编辑模板，按授权、技能、负荷和设备能力筛选，人工确认后建立真实独立子任务，按依赖发布并汇总 | test_orchestration 覆盖越权、循环、并发、工作区冲突、部分暂停、失败与人工验收。自动派发沿用已有独立订阅，权限未授予时仅手工处理 |
| F19 会话 | 已绑定执行身份和租约、尝试别名、步骤事件、受控旁路别名、30 秒限频、90 秒未知、断联重连、撤权过滤、办公室摘要 | 真实 MCP 分发使用合成凭证和 SQLite；Runner 用合成工作端。CLI 活动仅来自当前监督器关联子进程。跨客户端真实工作信号和大屏性能由主控联合验收 |
| F20 运行 | 06 预演与不可变快照、请求幂等、就绪发布、并行与汇合、任一分支人工收尾、退回保留有效交付、重新回归、根任务真人验收 | test_orchestration 使用真实建单、激活、送验、退回与验收服务，部分边界以显式历史数据构造。已验收分支退回后原回归结论不能直接复用 |
| F20 干预 | 异常筛选、催办、补材料、停止或接管请求、改派、暂停、恢复、终止、退回、超时拦截、并发限制、停机核实、重试预算与超限转人工 | 服务端两步确认，绑定身份、版本、尝试和影响，10 分钟过期。仅配置允许时请求终止本监督器启动的进程。进程退出、设备离线或租约过期不自动视为回执 |

## 文件和公共协作

- 05 后端为 [feature05](../../backend/src/task_center/feature05.py)、[execution_records](../../backend/src/task_center/execution_records.py)、[execution_status](../../backend/src/task_center/execution_status.py)、[handoff](../../backend/src/task_center/handoff.py)、[orchestration](../../backend/src/task_center/orchestration.py)、[runner](../../backend/src/task_center/agent_runner/runner.py)、[cli_dispatch](../../backend/src/task_center/agent_runner/cli_dispatch.py)、[迁移 0035](../../backend/migrations/versions/0035_feature05.py)。
- 页面为 [Feature05](../../frontend/src/components/Feature05.vue)、[HandoffPanel](../../frontend/src/components/HandoffPanel.vue)、[双语与动作](../../frontend/src/execution05.ts)。交接技能包含 [SKILL.md](../../skills/devflow-handoff/SKILL.md) 和 [本机检查](../../skills/devflow-handoff/scripts/check_workspace.py)。
- 05 新增 test_execution_status.py、test_handoff.py、test_orchestration.py、feature05.test.ts。公共注册、服务层保护、办公室消费、模板预演由 00、01、06 编写，05 已核对调用点。未编辑公共文件，未提交、推送、部署或安装真实宿主。

## 复测

仓库根目录命令如下。测试数据库、缓存、浏览器和隔离构建均使用 .agent-tmp/office-dev/05/。不并行运行同一个 pytest basetemp。

```bash
D="$PWD/.agent-tmp/office-dev/05"
mkdir -p "$D"
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$D/data" PYTHONPATH=backend/src \
  .venv/bin/python -m pytest -o cache_dir="$D/cache" --basetemp="$D/tests05" -q \
  backend/tests/{test_execution_status,test_handoff,test_handoff_web_guard,test_orchestration,test_devices,test_agent_runner,test_interactive_workbench,test_agent_subscription,test_mcp,test_cli_dispatch,test_worker_handoff}.py
npm --prefix frontend test -- tests/feature05.test.ts
git diff --check
```

- 前端 Vitest 3 项通过，独立 vue-tsc、Vite 构建通过。Chrome 无头 390px 用真实本地 TestClient 和合成账号，中文复核旧交接、英文终止、按分工建议保存模板、实例化后展示七节点均通过，无页面和请求错误。浏览器脚本在隔离目录，未加入产品代码。
- 0035 SQLite 内存库 upgrade / downgrade 验证五表字段及回退。真实部署升级、官方宿主安装、远程仓库同步、端到端真人停机和跨端接续均未进行。Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor 逐端待验，未以合成 CLI 测试代替。
- 下一接手人为 00，负责联合构建、全量回归、真实宿主试点安排。01 维护公共工具声明，06 维护预演模板。
- 最终按上述 11 个后端测试文件复跑，214 项通过，耗时 34.87 秒，含 0035 升降级、HTTP 会话与 CSRF、CLI 子进程、原服务人工验收与回归、any 分支和历史 ready 恢复。前一轮直接调用服务后未回滚预期拒绝的测试事务，导致下一连接写锁超时；测试补齐与请求依赖一致的回滚后复测通过。git diff --check 通过。
