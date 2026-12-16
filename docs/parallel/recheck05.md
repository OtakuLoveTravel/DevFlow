# 执行与编排复核

按[设计第 4 节](../devflow-product-design.md)复核[初次交付](result-05.md)。

- F11、F12 复跑停机控制、交接快照、接续及普通网页写入保护。跨设备同步仍依赖用户授权的实际执行器和仓库，未做外部真机联调。
- F13 本人执行页面现在区分推荐设备和冲突设备，解释暂停、离线、能力不足、类型限制及占用。不可派发设备不会混入候选。无项目权限或已撤销的设备不展示。
- F20 同一套依赖计算用于执行和主管页面。展示汇合规则、已收及缺失项编号和标题。上游返工后提示旧交付待复核，已明确取消的任一分支不计为缺失。条件分支另见模板预演复核。

在隔离数据目录使用[原验收环境](result-05.md)复测如下。

```bash
.venv/bin/python -m pytest -q backend/tests/{test_execution_status,test_handoff,test_handoff_web_guard,test_orchestration,test_devices}.py
npm --prefix frontend test -- tests/feature05.test.ts
(cd frontend && node_modules/.bin/vue-tsc --noEmit)
```

后端 58 项、前端 4 项及类型检查通过。首次前端测试被同名旧 JS 遮挡，移出生成文件后复测通过。
