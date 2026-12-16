# 03 验收记录

[接口、规则与操作](contract-03.md) · [分工](session-03.md)

| 工作包 | 已实现与证据 | 限制 |
| --- | --- | --- |
| F05 | inbox.py、InboxPanel.vue、feature03.py。覆盖本人消息、同类合并、已读、稍后、授权取消、退回、消息过期、投递未知。依赖及流程未汇合不显示开始提示，普通依赖验收、流程上游重新退回均已验证 | 插件走只读拉取与 Web 确认。未在真实宿主点击 |
| F09 规则 | workflow_rules.py、WorkflowRules.vue、records03.py、0033。支持所有者、项目、周期、到期、状态条件、时区、试算、草稿、运行记录、启停、免打扰和企业机器人。验证重复调度、跨日、暂停、过期权限、循环拒绝、未知投递与三种模拟渠道 | 未使用真实外部机器人或签名服务。禁用调度器时仅试算和查询 |
| F09 排期 | ScheduleBoard.vue、TimelinePanel.vue 和 feature03.py。项目看板、月历、甘特、重叠区间及确认后批量平移，测试冲突和回滚 | 不自动优化排期。跨项目负载与拖排不在本接口内 |
| F19 S2 | flow_events.py、records03.py、0033、feature03.ts。事务回滚、分页重放、范围与凭证游标、过期、撤权清屏、只读活动、F06 证据修订、乱序去重与迁移回退 | 使用轮询。原工位待办交主控，未再编辑。场景动画、执行会话上报、管理大屏与容量压测由其他会话负责 |
| 集成 | Feature03.vue 和 feature03.router 已由主控接入。MCP 注册器实际 dispatch、FastAPI TestClient 登录与 CSRF 在合成库验证 | Codex、Claude Desktop、CodeBuddy IDE、CodeBuddy Code CLI、Cursor 均未安装或实测。未进行生产部署、真实发送、全仓构建 |

## 复验

在仓库根目录使用现有依赖。最初确认缺少三个后端模块导致测试收集失败。依赖和流程根回归用例也已先复现失败，再验证修复。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/03/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests/test_{inbox,workflow_rules,flow_events,team_flow,office_api}.py
npm --prefix frontend test -- tests/feature03.test.ts tests/timeline-project.test.ts
git diff --check -- frontend/src/components/TimelinePanel.vue
```

测试文件为 [收件箱](../../backend/tests/test_inbox.py)、[规则](../../backend/tests/test_workflow_rules.py)、[事件](../../backend/tests/test_flow_events.py) 和 [界面](../../frontend/tests/feature03.test.ts)。模块类型检查使用临时 tsconfig 继承 frontend/tsconfig.json，入口限制为 Feature03.vue。全仓验证由 00 串行协调。

本轮最终结果为后端 31 项通过（03 自有 18 项，办公室联动 13 项），前端 11 项通过（03 自有 4 项，原甘特 7 项），Feature03 入口 vue-tsc --noEmit 通过，TimelinePanel.vue 的 git diff --check 通过。主控新增的 cursor_owner 已保留，已验证同一成员两枚凭证不能共用快照游标。下一接手人 00 负责全量回归和浏览器联调，01 负责真实宿主验收。
