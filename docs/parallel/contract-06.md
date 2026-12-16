# 06 材料、知识和流程模板对接

主控挂载 task_center.feature06.router 和 /feature-06 的 Feature06.vue。01 合并 feature06 模块工具字典和 execute。0036 独占，使用既有登录及 CSRF。所有样例为合成数据。

05 运行前在同一事务调用 `from task_center.flow_templates import preview_flow`，签名 `preview_flow(db, actor, template_version, project_id, task_id)`。template_version 是保存返回的不可变版本记录 ID 字符串。每次实例化重新校验，AppError 或 ready 为 false 必须阻止运行。返回：

```json
{"template_version":"v-id","project_id":"p1","task_id":"t1","task_version":1,"ready":true,"gaps":[],"stages":[["build"],["accept"]],"nodes":[{"id":"build","title":"开发","role":"开发","mode":"human","owner_id":"alice","after":[],"join":"all","workspace":"a","output":"代码","condition":null},{"id":"accept","title":"验收","role":"验收","mode":"human","owner_id":"bob","after":["build"],"join":"all","review":true,"output":"结论"}]}
```

mode 为 human/ai/hybrid。after 是前置 ID 数组。join 为 all/any，any 的 unselected 为 manual，未选分支须人工协调。condition 为 null 或 {field,value}，仅 type/priority/status，缺值或不匹配转人工。额外字段 skills、inputs、timeout_minutes、concurrency、on_failure、retry_limit、review、queue、fallback_id。05 负责锁定实例快照、幂等、实际授权、租约与干预。预演不产生执行权。停用或旧版本不能发起新实例。签名已与 contract-05.md 核对，实例运行由 05 对接。

Web 采用 /api/v1/feature-06/{操作名} POST，项目选项 GET /api/v1/feature-06。MCP 开放 search_similar_tasks、search_knowledge、save_knowledge_draft、preview_flow、extract_material、create_material_drafts，复杂编辑与人工审核回 Web。

## 联测记录

05 新增并发上限检查后，test_workspace_conflict_and_unauthorized_child 同时命中并发上限和工作区冲突，曾先返回 CONCURRENCY_LIMIT，断言要求 WORKSPACE_BUSY。请 05 核对返回顺序，或在仅测工作区时隔离并发条件。06 保持默认并发 1。

05 已将工作区检查放在并发检查之前，相关用例复测通过。实例化前仍须由 05 检查活动租约、执行状态和确认凭证。

## 操作与权限

- 00 在 /feature-06 挂载 Feature06.vue。Web GET /api/v1/feature-06 返回项目，其他操作使用同前缀 POST /{name}。全部依赖 get_principal，POST 携带会话 CSRF，请求体带 project_id。写入另传唯一 request_id，同一主体原样重试，参数变化返回冲突。只读成员沿用公共 POST 限制。
- options 返回当前项目的团队、成员、客户及本人的批次引用。extract_material 接受 text 或已授权的 file_id、source、scene、scene_version、customer_id、sheet（从 0 开始）。create_material_drafts 另传 owner_team_id 和 items，每项有 line、title、type、after（所选行号）。batch_details 用 batch_id 复核来源、项目与草稿可见性。个人场景通过 02 的 /today/capture 保存私有速记。
- search_similar_tasks、search_knowledge、export_knowledge 和 knowledge_inbox 接收 query、customer_id。未指定客户仅查无客户记录。知识适用版本参数 applies 按完整值匹配，忽略大小写和两端空白。prepare_knowledge 按 source_id、source_version 提取人工验收的交付摘要和测试证据。save_knowledge_draft 另传 symptom、cause、solution、verification、caution、applies；修订须传 previous。review_knowledge 传 entry_id、decision（publish/reject/retire）、days 和 note。knowledge_feedback 传 entry_id、action（cite/helpful/outdated）和 note。每个来源维护一条版本链，最新修订在重新审核前不进入发布结果。项目经理或管理员审核，禁止自审。
- list_flows 返回项目最新定义。simulate_flow 在保存前用 task_id 和 nodes 进行只读预演。save_flow 由管理员或项目经理保存 name、nodes、enabled，更新传 previous。preview_flow 用 task_id 和 template_version 重新核对已保存版本。返回 next（步骤到下游的映射）、impact（产物去向）、candidates（岗位候选人 ID）、stages 和 gaps。缺口如 owner、workspace_conflict、manual_condition、permission、reviewer、self_review。Web 编辑器按步骤显示依赖图，实际执行转到 /feature-05。
- MCP 的提取、相似任务和知识搜索需要 tasks:read。文件另需 files:read。草稿写需要 tasks:create，知识另需 tasks:read。预演需要 tasks:manage 和 tasks:read。任务来源按现有 scoped_task 或 scoped_member_task 核对，写入由公共分发器重放前执行 check_access。06 无在途任务写入、执行租约、设备控制、验收或授权工具。

## 合成材料示例

先调用 extract_material，再核对行号、原文与依赖。支持从 Web 取消或删减，未勾选行不会建单。下例以示意 ID 展示 create_material_drafts 的输入。

```json
{"request_id":"sample-06-001","project_id":"p1","owner_team_id":"team1","scene":"software","scene_version":1,"text":"前端页面\n后端接口\n回归测试\n记录纪要","items":[{"line":1,"title":"实现前端页面","type":"development"},{"line":2,"title":"补充后端接口","type":"development"},{"line":3,"title":"验证联调结果","type":"development","after":[1,2]}]}
```

无识别器的语音不上传，粘贴转写。截图按原有附件权限保存，补录说明。Word、文本和 PDF 使用既有解析结果。Excel 本地读取指定表前 2000 行、30 列，跳过公式。每次最多预览 100 个非空行，单行引用最多 2000 字，标题可编辑，每批最多 50 项。取消不会删除已上传原件。材料仅作为数据，无外部模型调用。
