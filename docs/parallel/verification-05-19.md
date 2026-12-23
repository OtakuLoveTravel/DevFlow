# 执行、办公室与编排核对记录

> 本页图片保留验收时的界面和数据。查看当前版本请打开[新版界面导览](../screenshots.md)或[虚拟办公室分布图](../assets/ui/office-scene-953b7e1fdf.webp)。

按[产品设计](../devflow-product-design.md)第 3～4 节、[总控任务](session-00.md)与[执行任务](session-05.md)核对。原有实现依据见[执行与交接契约](contract-05.md)及[上一轮复核](recheck05.md)。

| 工作包 | 已核对和补齐 | 自动化证据 |
| --- | --- | --- |
| F11 执行 | 交互会话、指定设备、自动订阅分别显示。手机或窄屏选任务后定位标题，可返回列表。任务列表每页 7 项，页面按内容自然滚动。已知步骤展示中英文名称，未知键保留在会话详情。任务原文、证据、费用和时间取原记录。保留手动刷新，重新显示页面时避开编辑、确认或设备弹窗。 | [状态](../../backend/tests/test_execution_status.py)、[步骤与分页](../../frontend/tests/feature05.test.ts) |
| F12 交接 | 复核冻结、停机、同步、重新领取、恢复和终止。本人执行页可查看同一任务中自己的既往交接证据。旧记录不提供重新领取操作。插件仍只取当前交接。 | [交接、接续与历史隔离](../../backend/tests/test_handoff.py)、[普通写入保护](../../backend/tests/test_handoff_web_guard.py) |
| F13 拆解 | 建议阶段展示技能匹配、负荷或指定验收人，列出同项目在办与本次拟分派数量。预览和确认重新计算，变更后须重审。本人可查设备冲突，授权和正式派发仍独立。 | [拆解与依赖](../../backend/tests/test_orchestration.py) |
| F19 工位 | 保留设计稿的场景、美术与步行动画。队列回放按记录的优先级、期限、建立时间排序。暂停验收、未认领和前置阻塞按当时状态归入等待。会话按尝试、别名和步骤分别回放。辅助会话等待不覆盖主会话。展示同一任务已记录的版本、退回、验收、停机、恢复、主管干预和下游负责人，历史角色缺失时不猜测。 | [工位权限与版本](../../backend/tests/test_team_flow.py)、[回放](../../frontend/tests/office.test.ts)、[场景](../../frontend/tests/office-scene.test.ts)、[增量](../../backend/tests/test_flow_events.py) |
| F20 实例与干预 | 流程和工位共用就绪判定。上游返工后，受影响的旧验收、旧送验进入待复核，其他分支保留。已过期的成果不计通过，人工关口显示验收人。退回确认展示具体前置任务和交付版本。 | [预演](../../backend/tests/test_flow_templates.py)、[实例、干预与工位一致性](../../backend/tests/test_orchestration.py) |

## 复测

仓库根目录执行以下命令。测试使用隔离样本，不操作登录账号或演练库。

```bash
D="$PWD/.agent-tmp/design-review-05"
mkdir -p "$D"
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$D/data" PYTHONPATH=backend/src \
 .venv/bin/python -m pytest -q -o cache_dir="$D/cache" --basetemp="$D/tmp" \
 backend/tests/{test_team_flow,test_execution_status,test_handoff,test_handoff_web_guard,test_orchestration,test_codex_relay,test_flow_templates,test_flow_events}.py
(cd frontend && npm test -- tests/feature05.test.ts tests/office*.test.ts tests/i18n.test.ts tests/no-auto-refresh.test.ts)
(cd frontend && node_modules/.bin/vue-tsc --noEmit)
```

后端 89 项、前端 7 个文件共 46 项通过。vue-tsc --noEmit 类型检查通过。

## 适用范围

- 回放按照事件中的角色、任务和公开信号恢复。新增的前置依据只记录动作当时是否被阻塞，不把不可见前置编号写入公共事件。没有该时点证据的旧版本不能重建历史依赖、历史标题或运行信号。
- 办公室仅提供可见任务的状态，无法证明真人在岗。通过查看任务进入现有纠错、阻塞、验收及改派流程。当前办公室的主管下钻、人工刷新和只读接口见[联合记录](progress.md)。
- 本轮未在真实宿主间转交、推送仓库或更改系统配置。真实客户端权限、停机、同步、接力及桌面与网站的最终滚动表现需独立联调。以往性能样本见[压力记录](office-load.md)，不充当本轮性能结果。

## 执行与交接页面的二次核对

按 F11–F13 检查管理人员打开页面后能否识别执行人、提交人、接手记录与下一步。原页面的交付仅提供时间和版本，设备、接力证据和操作表单占据了主要位置。本次调整如下。

- 保留七条分页、任务切换后的标题焦点、窄屏返回列表和页面自然滚动。列表附上可见的执行人姓名。已验收任务优先呈现交付摘要、实际提交人与验收记录。进行中的任务只显示有效执行信号，待验收时显示验收人，流程未就绪时标记可见的前置责任人。
- 05 专属 Web 详情沿用任务访问检查、交付读取和已公开的交接事件。会话按首次收到公开上报的顺序编号，逐步骤展示最近状态，接收记录按服务端时间插入。交接接收事件只证明相应成员已接手，不推断具体设备、接收会话或实际工时。私有交接证据仍按原权限展示，未扩大 MCP 投影范围。
- 版本、步骤键、会话别名、设备明细和冲突归入折叠内容。已验收任务只在展开时展示可用管理操作。需要确认的操作保留版本、影响范围与停机检查。

本次隔离验证通过 37 项后端和 14 项前端用例，类型检查通过。实际浏览器加载新代码后的视觉检查由集成会话负责。

```sh
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-05/data" .venv/bin/python -m pytest -q --tb=short backend/tests/test_handoff.py backend/tests/test_orchestration.py
cd frontend
npm test -- tests/feature05.test.ts tests/no-auto-refresh.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## 工牌与交接动画复查

[途中截图](office-handoff.png)取自当前 OfficeScene 组件。用隔离的离线浏览器加载四位合成人员和一个空位，陈晨正把 TC-DEMO-002 交给组织管理员。截取时小人位于林悦的工牌下方，编号与队列可同时读取。图中为组件示意，未连接演练库或真实会话。

- 保持原房间、人物尺寸、送达和回座过程。固定工牌坐标，按桌椅、行人与文件、工牌的顺序绘制。竖向行走经过工牌之间的空隙，横向经过下方走廊。同步更新独立演示中的路线。
- 工位没有已知客户端或执行方式时不再绘制破折号，焦点横条不附加空分隔符。既有客户端、验收人、并行数和空位仍正常显示。
- 自动检查每条同室、跨室及公共收件位路线的 441 个采样点，包含发髻、耳机、手臂、鞋和文件边界，检查其不与任一工牌选中边框相交。另测两人同时交接、送达与文件留在目标桌面。该检查不代表任意多条路径之间完全无人物重叠。

汇总栏的在做、交接、等待或异常、摸鱼按工位计，队列和焦点横条的等待按事项计。中英文都明确单位，隔离浏览器在 360 像素视口下验证汇总自动折行且无横向溢出。前端 29 项测试及类型检查通过。

```sh
cd frontend
npm test -- tests/office-scene.test.ts tests/office.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## 管理者和验收人复核（2026-12-16）

- F19 将待协调与验收合成工位区上方的一行摘要，展开后按受阻下游数量、是否阻塞、已记录的等待时间排序，每页五项。待认领可单独筛选。会话信号缺失只提示核实，不推断已停机或失败，不自动改派。管理与执行入口取决于本人身份及服务端授权，其他观察者可查看已授权任务。
- 工位跳转 `/feature-05?task=…` 以当前授权列表和详情中的任务编号相互核对，定位到对应页。切换任务清除上一次的预览和原因，筛选排除当前任务时收起操作，手动翻页后再刷新保留页码。撤销权限、未知编号或迟到的响应不能让操作落到另一任务。
- 手工核对交付时，可在工位的交付页或交接记录选择历史版本。任务详情定位到该次交付，旧版显示最新版本号，失效链接给出提示。点击不会发起写操作。验收仍只针对最新交付。
- F11、F12 关闭已验收或已取消任务的新催办、补材料、停机、接管与重试请求，服务端在原请求幂等检查之后验证。正常的退回返工、已有交付查阅与测试记录仍按原权限控制。

隔离服务和组件测试覆盖真实任务发布、送验、验收、返工、心跳超时、跳转第二页、切换任务、撤权、核对历史版本和只读观察者。含关联模块的后端 105 项、前端 129 项通过，类型检查通过。组件测试使用内存路由与模拟读取，未据此判定实际浏览器动画、双视图布局或外部客户端联调通过。

```sh
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-05/recheck" .venv/bin/python -m pytest -q --tb=short backend/tests/test_{manager_workflow,project_risks,feature04,brief_cutoff,handoff,office_api,team_flow,workflow_rules,orchestration,office_plugin_contract}.py
cd frontend
npm test -- tests/office{,-focus,-scene,-templates}.test.ts tests/feature0{3,4,5}.test.ts tests/task-*.test.ts tests/manager-workflow.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F19 直达、交付与等待时间复核（2026-12-16）

1. 从任务详情打开虚拟办公室，核对动画区、步骤和工位归属。待验收优先验收人，已验收按原执行人、交付人、验收人依次定位可见工位，缺席时仅显示获准的任务记录。未领取的任务在公共收件位打开，不归给发布者。无权或失效时提示不可用，关闭旧抽屉。普通入口保留原默认布局。初次加载不重播旧送件，选中并行任务不修改真实队列。关闭抽屉后切回标签页不会自动重开。
2. 在成员列表展开“今日已交付”，同一任务先后提交两次，点每个版本都传递对应的交付 ID，详情验收仍限定最新版本。
3. “已等待超过一小时”按服务端快照或回放时点，与最近送验、交接冻结或连续阻塞的起点计算。普通更新不重置等待，解除后再次阻塞重新计时。整一小时不算超过，缺少起点不计入超时并在抽屉说明。

[新增用例](../../frontend/tests/office-links.test.ts)使用模拟读取、内存路由和组件方法验证以上逻辑。以下 6 个测试文件共 48 项通过。类型检查当时另有并行开发的地图组件 OfficeCommons、OfficeMap 报错，需以合并后的复测为准。本轮未操作真实用户设备或浏览器。

```sh
cd frontend
npm test -- tests/office{,-focus,-scene,-links,-templates}.test.ts tests/manager-workflow.test.ts
node_modules/.bin/vue-tsc --noEmit
```
