# 接入中心、开放平台及办公室入口复核

按[设计 F01、F18、F19](../devflow-product-design.md)复核[首轮记录](result-01.md)，保留[客户端验收边界](client-matrix.md)。

- 已发布的 MCP Apps v2 任务卡片增加虚拟办公室入口，任务 ID 由工作台结果提供。草稿不显示。CodeBuddy IDE 侧栏仅接受固定平台来源的 /office?task=任务ID，拒绝附加参数与非标准路径。浏览器使用当前登录身份重新鉴权，不转交插件凭证。
- 共用插件操作说明已加入无卡片时的链接、任务节点查询、项目事件增量及上报限制。get_node_activity 现在返回 as_of，入参 run_id、node_id 分别取快照节点 run_id、id。list_flow_events 的 run_id 使用项目 ID，沿用获准快照的游标。普通工作台仍不提供管理工具，旧版 v1 卡片未增加新操作。
- F18 复核[开放平台契约](integration-api.md)与本机容量用例，未改变协议、订阅授权和回执格式。未部署或外发任何包。

执行以下命令，前六个文件合计 42 项通过。依照[浏览器说明](../plugin-e2e.md)配置 NODE_PATH 后，桌面和触屏共 2 项通过，核验了草稿隐藏和发布后宿主收到办公室 URL。测试使用真实 Chrome 与模拟宿主，不代表各桌面客户端原生验收。

```bash
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/recheck06" PYTHONPATH=backend/src
.venv/bin/python -m pytest -q backend/tests/test_plugin_workbench.py backend/tests/test_codebuddy_sidecar.py backend/tests/test_flow_events.py backend/tests/test_team_flow.py backend/tests/test_integration_contract.py backend/tests/test_integration_capacity.py
DEVFLOW_PLUGIN_BROWSER=1 .venv/bin/python -m pytest -q backend/tests/test_plugin_browser.py
```
