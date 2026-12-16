# 材料、知识与流程定义复核

依据[产品设计](../devflow-product-design.md)的 F08、F10 和 F20 定义及预演部分，接续[原交付记录](result-06.md)。

- F08 原先逐行产生候选，同一行中的多个岗位无法拆开。会议纪要现在支持按中文标点和英文逗号、分号分隔明确的前端、后端、测试和文档分句，保留行号与分句位置，合并测试依赖。仍需逐项选中确认。语音和图片没有可用识别器时使用手工转写。
- F10 原先只有材料草稿和知识页可以查相似任务。普通新建任务选择客户后，展开“查找同一客户的相似任务和已发布方案”，输入关键词或沿用标题，可按适用版本过滤。查询按钮才触发读取，不自动上传输入内容。任务版本取 fields.applies，知识取审核发布的适用版本。修改项目、客户或查询条件后清空结果并忽略旧响应。仅做关键词匹配。
- F20 原先预演的材料去向只有步骤名，现列出每一步及接收步骤的责任人或队列和兜底负责人。正式运行和干预由执行模块另验。

在仓库根目录验证，后端 14 项、前端 7 项及类型检查通过。未执行本轮真实宿主和浏览器验收。

```bash
mkdir -p .agent-tmp/recheck06
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/recheck06" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/test_material_drafts.py backend/tests/test_knowledge.py backend/tests/test_flow_templates.py -q
npm --prefix frontend test -- tests/office-templates.test.ts tests/feature06.test.ts
(cd frontend && node_modules/.bin/vue-tsc --noEmit)
```

## F20 条件分支追加复核

- 原先任何条件不匹配都退回人工。现在明确设置任一汇合且条件值已知时，未命中分支和仅依赖该分支的后续步骤不生成子任务。预演、实例确认和运行快照列出 skipped，保留命中步骤的真实依赖和唯一人工验收。已创建的任务不会自动取消。
- 缺少条件值、所有分支都不匹配、必需输入缺失、悬空上游或试图绕开人工审核时仍阻止运行。运行中的任一汇合未选分支仍需人工处置。
- 后端 test_flow_templates.py、test_orchestration.py 合计 17 项通过，覆盖预演、操作确认、实际创建的子任务集合与依赖放行。前端 feature05.test.ts、feature06.test.ts 合计 7 项通过。追加复核时全量类型检查报告办公室目录 project_id 缺失，已转交主控。
