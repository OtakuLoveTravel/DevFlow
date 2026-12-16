# 开发活动、证据报告与项目助理复核

对照[设计第 4 节](../devflow-product-design.md)，在[已有能力](result-04.md)上补充以下行为。

- F06 结构化活动新增 GitHub 风格 deployment、deployment_status 和 GitLab 风格 build 事件转换。需来源携带与项目绑定一致的 full_name 或 path_with_namespace，缺失时可按通用 activities 格式提供。无唯一任务号继续待核。使用合成载荷测试，未在外部仓库安装。
- F07 晨会提纲加入查询时仍在进行中的任务号，与送验、通过、问题和下一步分别列出。新快照和导出使用同一份提纲，不改写旧快照。
- F14 新增北京时间当天到期和当天验收两组可下钻任务，提前或延期验收计入实际验收日。风险标注任务记录、CI、执行尝试、验收、送验或周容量来源。插件摘要返回未忽略总数及同项目、同日期的展开调用参数。当前状态与历史事件含义沿用原口径，无法查证的发生时间保留未知。

按原验收环境使用隔离数据目录运行以下命令。

```bash
.venv/bin/python -m pytest -q backend/tests/{test_activity,test_feature04,test_project_risks}.py
npm --prefix frontend test -- tests/feature04.test.ts
```

后端 39 项、前端 4 项通过。一次测试忽略夹具自带的一条逾期项，已改成同时核对展开总数和五条实际记录。外部真实回调、Office 排版及正式发信未测试。
