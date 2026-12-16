# 个人工作台复核

对照[产品设计 F03、F04、F15](../devflow-product-design.md)与[原记录](result-02.md)。

- F03 原先未完成的速记会跨日显示，但前一天的重点顺序无法沿用。Web 和 get_today_plan 增加 carry_focus，按昨天的顺序筛出今天仍可见、未结束、未延后且尚未置顶的条目，仅提供剩余空位数。点击「延续昨日重点」后走原个人计划版本检查，不覆盖已选重点。
- F04 修复同名项目回落到当前项目的问题，存在歧义时需手选。批量表单按行隔离推荐执行人，切换团队或截止日期清除该行旧建议，补充类型和团队缺项高亮。避免把 Debug、workflow、highlights 误判为缺陷、低优先级、高优先级。
- F15 在手机和桌面共用的计划页加入个人简报，展示选定日期各分组数、需关注数、待验收直达按钮。团队任务按实时授权快照显示。语音包、相机和真机安装未验证。无新增离线缓存。
- 复验通过后端 29 项、前端 17 项，以及 Feature02 入口 vue-tsc --noEmit。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/02/recheck" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/test_today_plan.py backend/tests/test_plugin_workbench.py -q --tb=short
cd frontend
npm test -- tests/onboarding.test.ts tests/workbench.test.ts
node_modules/.bin/vue-tsc --noEmit --strict --skipLibCheck --target ES2022 --module ESNext --moduleResolution Bundler --resolveJsonModule --types vite/client,node src/components/Feature02.vue src/personalEntry.ts tests/onboarding.test.ts
```
