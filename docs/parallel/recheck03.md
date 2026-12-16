# 收件箱和自动化复核

对照[设计 F05、F09](../devflow-product-design.md)与[原验收](result-03.md)。本轮补充以下行为，取代原验收中不支持日历拖排的说明。

- F05 保留按任务、类别、版本重算，已读不完成，稍后单独查看，关注及免打扰沿用个人设置。补充 Web 与 MCP 共用的 summary，按当前筛选的完整结果统计任务去重数、未读消息数和分类数，不受分页大小影响。点全部视图的分类计数可切换分类。
- F09 已有规则试算、周期草稿、到期与状态提醒、时区、停用、运行日志及企业摘要。原排期仅展示编号对。现在 Web 和 MCP 的 conflict_details 含执行人和实际交集日期，按查询日期裁剪，保留 conflicts 兼容字段。
- 截止日历可拖动任务到目标日期。拖动已勾选的任务会带动所选集合，未选中的任务单独移动。拖动只生成截止日期预览，填原因并确认后才按原服务规则平移全套计划日期。触屏可勾选并填天数。任务版本变化、失权、租约和日期越界仍阻止写入。跨项目优化不在排期接口内。
- 本机以下后端 19 项、前端 12 项及 Feature03 入口 vue-tsc 通过。测试覆盖分页摘要、冲突明细、批量回滚、跨月和闰年日期计算。未对真实企业频道投递，未在触屏真机执行拖动。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/03/recheck" PYTHONPATH=backend/src .venv/bin/python -m pytest -q backend/tests/test_{inbox,workflow_rules,flow_events}.py
npm --prefix frontend test -- tests/feature03.test.ts tests/timeline-project.test.ts
```
