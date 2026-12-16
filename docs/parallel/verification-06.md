# 从材料建任务、查解决办法和分工预览验收

依据[产品设计](../devflow-product-design.md)和[会话 06 任务书](session-06.md)。本次专查 F08、F10 与 F20 的定义和试排，实例运行与主管干预由[会话 05](session-05.md)负责。此前的初次记录保留在[会话 06 交付记录](result-06.md)。

## 摘录保存与分享

「任务中心 → 批量建单」下的摘录规则默认只让本人看到所选原文。标题和任务分工仍按任务权限显示。项目负责人可设新摘录保留期，并允许作者逐批分享粘贴的原文。只有能查看整批任务的项目成员能按授权查看，带附件的批次不开放分享。更改规则会停止旧分享，不会追溯修改既有保留期。

到期后读取立即受限，维护时清理摘录及对原件的引用。任务和原附件有各自的生命周期，不能把摘录到期当成删除附件。[策略测试](../../backend/tests/test_material_policy.py)与[浏览器验证](../../backend/tests/workspace_browser.cjs)覆盖期限、分享、取消和撤回。真实识别环境的补测见[识别复核](verification-recognition.md)。

## 建议走查顺序

1. 进入 `/feature-06`，选择项目，粘贴「前端调整导出按钮，后端补充日期筛选，测试确认导出结果。」点「整理待办」。三项均默认未选，测试依赖前两项。可直接改标题与类型，展开「更多」核对来源和原文，调整执行人、验收人和先后顺序，或移除不需要的项。未选依赖时按任务名提示缺少的项。勾选并保存只创建草稿，不能自动发布或授权。上传原件和原文引用继承访问限制，不会把附件自动共享给项目。点击取消保留已上传原件。
2. 「分工示例」以步骤表展示七种工作。团队示例可试选各岗位人选，结果只供对照，不写入真实分派。点击「把步骤加入待办清单」回到编辑框。个人清单只支持私有速记，切换到项目清单前须先处理个人内容。
3. 「查解决办法」按客户、关键词、版本查已发布方案，可展开查看验证、来源及反馈。未选客户仅查无客户记录。已验收的相关任务可整理成方案，人工脱敏并由另一位有权审核的人发布。检索与导出会重查来源任务、交付版本和当前权限。来源变更导致旧方案不可用时，原作者或管理人可以依照新来源重建，不能从失效方案复制旧内容。
4. 「安排流程」选已有流程或新建研发、文档、工单、空白流程。选任务预览分工，核对责任人、技能、工作区、交付去向及未选分支。不允许只有验收步骤的空流程，停用账号不再列入候选，流程不得让主任务执行人或协作者自验。任一汇合可裁剪未命中条件分支，不能绕过必需输入、最终人工审核或许可。

## 可选的团队服务器本地识别

默认关闭，不下载模型，不自动发起识别。只允许登录且有项目权限的非只读成员手动触发。系统保持原有通用附件白名单。

- 截图识别需要服务器 Python 环境安装 Pillow 和 pytesseract，管理员用 `DEVFLOW_TESSERACT` 指定本机 Tesseract 可执行文件绝对路径，并准备 chi_sim 与 eng 语言包。选择 PNG/JPEG 上传，点击截图识别前再次核对原件权限。限制 1200 万像素，识别超时 25 秒。
- 音频识别需要服务器 Python 环境安装 vosk，管理员用 `DEVFLOW_VOSK_MODEL` 指向已离线准备好的模型目录绝对路径。选择音频后先留在浏览器，点击转写才把浏览器转换的单声道 16 kHz、16 位 PCM WAV 提交至当前团队服务。最多 10 MiB、5 分钟，不在附件库保存音频原件。识别结果先进入可编辑原文框。
- 识别依赖缺失、输入不支持或未识别出文字时，手工补充截图说明或粘贴语音转写即可。测试环境未安装 OCR 或语音模型，已用模拟识别器验证入口与权限，未验证真实识别率、语言包及各浏览器解码能力。

## 智能体

- `extract_material` 返回可编辑候选、来源位置、疑问和依赖。用户确认后将 `source_digest` 原样传给 `create_material_drafts`，防止确认期间候选源变化。Web 已默认传递，旧协议不传该字段时不校验摘要。无可用原文返回手填入口。图片识别和音频处理只在 Web 由用户主动发起。
- `search_similar_tasks` 优先返回同客户及授权范围内的标题、编号字面命中，其次按中文连续双字和英文词组匹配。无外部向量服务。新增 `prepare_knowledge` 获取已验收来源的预填内容，`save_knowledge_draft` 仅保存待审版本。发布和复核保留人工操作。
- 新增 `list_flow_templates` 读取有效流程名称和版本 ID，然后调用 `preview_flow` 试排。均要求授权项目和管理、读取范围。模板编辑仍在网页完成。
- 本次测试覆盖服务分发、合成凭证与 Web 接口。Codex、Claude Desktop、CodeBuddy IDE、Code CLI、Cursor 真实账号及各自渲染和安装需按[客户端矩阵](client-matrix.md)独立核验。

## 复现

三个新增用例先复现停用账号仍进入候选、原件位置与摘要缺失、旧版本方案无法重建。修复后后端 87 项通过，前端 9 项通过，vue-tsc 无错误。测试采用临时合成数据、内存 Vue 渲染和 Chromium 之外的纯音频编码测试，未在本会话操作真实账号、GUI 或打包。

```bash
mkdir -p .agent-tmp/design-review-06
export PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-06/data" PYTHONPATH=backend/src
.venv/bin/python -m pytest --basetemp="$PWD/.agent-tmp/design-review-06/tests" backend/tests/test_material_drafts.py backend/tests/test_knowledge.py backend/tests/test_flow_templates.py backend/tests/test_orchestration.py backend/tests/test_integration_contract.py backend/tests/test_mcp.py -q
npm --prefix frontend test -- tests/office-templates.test.ts tests/feature06.test.ts
(cd frontend && node_modules/.bin/vue-tsc --noEmit --pretty false)
```

## F08 材料核对与手工分工复查

- 在会议纪要中分两行粘贴「周五前修复导出乱码」「核对移动端验收入口」，点击「整理待办」。预期分别推荐缺陷、开发任务。办公材料不会一律作为文件任务。判断依据为本地关键词，用户可改类型。
- 每项默认仅显示勾选、标题、类型和「更多」。小屏下类型单独排列。展开后可核对原文、查看相似任务、调整顺序、手选执行人与验收人或移除。收起后仅已分工的项目显示对应姓名。成员限当前项目可选成员，支持暂不指定，禁止执行人自验。
- 全部候选默认未选，保存时只提交明确选中的草稿，保留原始证据。正文或来源改变时废弃旧结果。Web 预览摘要绑定账号、项目、客户、来源和材料内容，服务端保存前复算。沿用原有兼容机制，旧客户端不传摘要时不会检查预览版本。
- 「保存草稿」在依赖缺失、相互等待或未填写标题时不可提交。进行中的重复点击会被忽略，原参数重试复用请求号。当前页面会记录已保存的原文行，重整同一材料时提示已保存。刷新页面后不做跨批次内容去重，可主动查相似任务。个人清单独立保存为本人速记，不提交任务、成员或团队分工。
- 隔离验证通过后端 10 项、前端 7 项和类型检查。组件测试用本地内存渲染验证折叠、展开和确认，未上传实际业务文件。实机桌面与手机排版由集成会话复核。

```sh
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-05/data" .venv/bin/python -m pytest -q --tb=short backend/tests/test_material_drafts.py
cd frontend
npm test -- tests/feature06.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F10 与流程编辑的未保存保护

- 在[查解决办法](../../frontend/src/components/KnowledgePanel.vue)中，每个案例版本各有审核意见、有效期和反馈输入。送审、审核或反馈成功只清除相应编辑，提交失败可以重试。重新查找、切换客户或修订其他方案时，覆盖修改前会先确认。
- [安排流程](../../frontend/src/components/FlowEditor.vue)区分模板示例和人工修改。单纯打开、试排、撤回修改或成功保存不产生离开提示。未保存的修改在切换页签时保留，替换流程、切换项目、刷新浏览器和离开页面时有保护。材料、方案和流程共用页面离开判断，并同步到已有的桌面未保存提示。没有向本地存储写入草稿。
- [四页签内存交互测试](../../frontend/tests/feature06.test.ts)以模拟接口核对两条不同审核意见、改动撤销、离开提示、中英文、保存失败、重试成功和账号变化。下列 8 项及源码类型检查通过，未操作真实账号或桌面客户端。

```bash
cd frontend
npm test -- tests/feature06.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F20 试排后核对并运行

[流程编辑](../../frontend/src/components/FlowEditor.vue)仅对已保存且试排通过的版本提供跨页链接，携带任务 ID、任务版本及流程版本 ID。[执行与交接](../../frontend/src/components/Feature05.vue)从当前可见任务定位项目，检查当前操作权限、任务状态、可用模板，再做一次只读试排。任务不可见时不回落到第一项。过期、冻结、无权或缺少必需信息时不预选，不自动派发。切换任务清除原模板及确认信息。

使用者先点「核对影响」查看实际分工，再点「确认创建并发布就绪步骤」。服务端仍校验当前任务、流程及确认内容。第一次核对后任务或模板变更，旧确认不能创建流程。

[前端跨页用例](../../frontend/tests/flow-navigation.test.ts)和[后端确认用例](../../backend/tests/test_flow_navigation.py)采用内存路由、模拟请求及隔离库。下列范围覆盖后端 23 项、前端 39 项及源码类型检查，不涉及真实派发或客户端操作。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/f20/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q --tb=short backend/tests/test_{flow_navigation,orchestration,flow_templates}.py
cd frontend
npm test -- tests/{feature05,feature06,flow-navigation,manager-workflow}.test.ts
node_modules/.bin/vue-tsc --noEmit
```

## F08 原件与全站清理边界

- [未关联附件清理](../../backend/src/task_center/integrations/retention.py)在每次预览、确认及自动清理时按当前数据库重查材料引用。仅将材料批次的顶层原件编号视为关联，不检索原文、反馈或案例正文。缺少新摘要的历史批次同样受保护，早于迁移 0036 的旧库保留原有判断。清理预览后新增原件关联会使旧确认失效。
- [合成回归](../../backend/tests/test_material_retention.py)先复现三个错误，再验证隔离恢复后按副本重算、解除引用后恢复清理资格、非作者不可读及自动清理保留原件。下列范围通过 56 项。此处仅说明全站未关联附件策略，不调整项目保留期限或批次访问授权。未读取或修改真实备份。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/retention/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q --tb=short backend/tests/test_{material_retention,retention_policy,backup_retention,material_drafts,knowledge,recovery}.py
```

## F10 明确关联任务的引用与同项目刷新

- 在[查解决办法](../../frontend/src/components/KnowledgePanel.vue)选择已发布案例的「登记引用」，可按任务号或标题检索同项目、同客户的目标任务。默认不选，不从备注猜测任务。保留只登记引用的旧方式和原请求摘要。草稿、终止任务、案例来源本身及不可见任务都不能被关联。此动作不修改任务或交付。
- [服务层](../../backend/src/task_center/knowledge.py)在写入、重复请求、反馈列表及指标计算时重新核对来源与目标。无权查看目标时不展示关联反馈。指标以实际引用时间为准，在统计范围内按目标任务去重，并与工作记录中的显式案例引用合并。仅有备注不进入任务引用率。无内容版本表的历史库不推测引用。
- 同项目刷新先隐藏旧结果，再重新查询。仍获授权的方案和意见继续编辑，网络异常可重新加载；失效来源或任务相关内容清除后提示。验证使用模拟请求、内存组件、合成任务与隔离恢复副本。另含项目材料到期后解除引用、全站确认清理原件并保留草稿的衔接验证。
- [引用服务回归](../../backend/tests/test_knowledge_citation.py)、[组件回归](../../frontend/tests/knowledge-citation.test.ts)和相关既有测试合计后端 77 项、前端 12 项，源码类型检查通过。下列计数包含此前重复运行的范围。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/quality-ui/f10/data" PYTHONPATH=backend/src .venv/bin/python -m pytest -q --tb=short backend/tests/test_{knowledge_citation,knowledge,project_risks,project_metrics,material_policy,material_retention,retention_policy,backup_retention,material_drafts,recovery}.py
cd frontend
npm test -- tests/{knowledge-citation,feature06}.test.ts
node_modules/.bin/vue-tsc --noEmit
```
