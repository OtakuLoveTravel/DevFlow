# 第一次使用 DevFlow · 四轮上手与源码练习

2026-12-28 · 面向一个人兼顾需求、开发、测试和运维的使用者，也适用于团队成员。基于当前工作区源码，页面示例来自隔离账号和合成任务。已发布镜像可能有差异。

**从「我的任务 → 今日计划」开始。** 如果今天只做一件事，就把这件事写进输入框。没有原单、工作已经做完时直接选「补录已完成」。已有单时，在原单上选「我已做完」或「提交验收」。本人办理全程不需要 AI 授权。

## 四轮做了什么

| 轮次和新增功能 | 界面好看 | 功能好用 | 操作简单 | 智能判断 | 去 AI 风格化 |
| --- | --- | --- | --- | --- | --- |
| 一 · 首个项目和本人待办 | 空白页先显示一个输入框 | 标出项目任务与私人速记的可见范围 | 项目和团队唯一时填标题即可 | 本地识别日期，建议可以撤销 | 写下工作就能办，不用先和助手对话 |
| 二 · 进展转交付和取回文字 | 常用字段在上，链接和验证信息按需展开 | 意外关窗可续写，认领冲突可取回文字 | 原单可以直接提交，进度说明可复用 | 根据状态、交付要求和权限显示动作 | 直接说明谁来验收、还缺什么 |
| 三 · 查看下一项和本人接手 | 阻塞原因和可选动作放在一起 | 受阻时保留原任务，独立事项还能继续 | 本人接开发或测试无需再次领取 | 按前置和实际占用排除不可做事项 | 显示具体任务名，让本人决定是否接手 |
| 四 · 个人简报 | 数字和短横条对齐，窄屏单列 | 点数字核对任务，关闭详情后保留筛选 | 直接在结果上处理和验收 | 根据最近一次送验时间算出等待时长 | 分开写清本人补录和验收结果，不生成评价 |

## GitHub 学习路线

星数是本次访问 GitHub 仓库页时显示的近似值，会变化。下面的链接包含仓库和对应的操作说明或源码。本轮借鉴交互和判断方法，没有拷贝外部实现或接入第三方服务。

| 轮次 | 仓库 | 建议先看的内容 | 在 DevFlow 上做一次练习 |
| --- | --- | --- | --- |
| 一 | [Memos · 65.3k](https://github.com/usememos/memos) | [从日历补记并核对可见范围](https://usememos.com/docs/usage/memos)，再读 [Home.tsx](https://github.com/usememos/memos/blob/main/web/src/pages/Home.tsx) 里日期与编辑器的关系 | 从昨天的计划补一项工作，区分实际完成日、登记时间和谁能看 |
| 一 | [Super Productivity · 25.0k](https://github.com/super-productivity/super-productivity) | [快捷添加和日期输入](https://super-productivity.com/docs/how-to/add-tasks/)，对照[日期建议失效的问题单](https://github.com/super-productivity/super-productivity/issues/10457)，看为什么要把输入建议和最终日期一起测 | 输入「核对账单，明天截止」，采用建议，再撤销。另试「明天截止吗？」 |
| 二 | [Plane · 64.7k](https://github.com/makeplane/plane) | [创建工作项](https://docs.plane.so/work-items/create-and-manage-work-items)和[保存、放弃、取消关闭的区别](https://docs.plane.so/core-concepts/drafts)，对照[草稿列表和快捷操作组件](https://github.com/makeplane/plane/tree/preview/apps/web/core/components/issues/workspace-draft) | 关掉写了一半的交付窗口，重开同一单。换一张单确认不会串入文字 |
| 三 | [Apache Airflow · 48.1k](https://github.com/apache/airflow) | [上游依赖和任务状态](https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/tasks.html)，再读[触发规则检查](https://github.com/apache/airflow/blob/main/airflow-core/src/airflow/ti_deps/deps/trigger_rule_dep.py) | 让 B 依赖 A，C 独立。A 受阻时看 C，A 验收后看 B |
| 三 | [n8n · 215.8k](https://github.com/n8n-io/n8n) | 对比[节点遇错时的处理分支](https://docs.n8n.io/workflows/components/nodes/)与[工作流错误处理](https://docs.n8n.io/flow-logic/error-handling/)，在[执行器](https://github.com/n8n-io/n8n/blob/master/packages/core/src/execution-engine/workflow-execute.ts)里搜索 `continueErrorOutput` | 保留 A 的原因和预计解除日期，打开 C 后再回来处理 A |
| 四 | [Metabase · 51.2k](https://github.com/metabase/metabase) | [点击图表更新筛选](https://www.metabase.com/docs/latest/dashboards/interactive)，也可读[仓库里的交互说明](https://github.com/metabase/metabase/blob/master/docs/dashboards/interactive.md) | 点「送验满 24 小时」，逐条核对等待时长和任务数，清除筛选 |
| 四 | [Grafana · 78.6k](https://github.com/grafana/grafana) | [从图表带着上下文进入详情](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/configure-data-links/)，在[仓库文档](https://github.com/grafana/grafana/blob/main/docs/sources/visualizations/panels-visualizations/configure-data-links/index.md)中对照时间与字段变量 | 打开一张明细再关闭。继续处理原列表里的下一件事情 |

## 从空白项目到第一笔交付

用 390 像素宽的手机视口看同一个空计划。旧版先显示零条待办，用户需要先弄明白速记和建单。现在可以直接输入标题，再按情况补记已经做完的工作。

| 调整前的空计划 | 现在的空计划 | 补录时核对完成日 |
| --- | --- | --- |
| ![原版空白页与入口](assets/first-use/before.png) | ![首次打开今日计划](assets/first-use/start.png) | ![核对补录标题与实际完成日](assets/first-use/completed.png) |

1. **创建项目。** 空库管理员在首页填写项目名。已有团队就选一个，没有团队时页面说明将一并创建同名团队。无项目权限的成员可先记私人速记，加入项目后重新检查。多个项目或团队需要本人核对，选择暂停项目时不能发布。
2. **选对入口。** 「添加待办」直接发布到可见项目，默认由本人执行和验收。「记一件事」只记在个人计划里。首次使用的「快速建单」、计划里的「新建草稿」和新建窗口里的「团队草稿」适合先核对分工再发布。手机可从计划右上角的「…」找到速记和新建草稿。
3. **写错入口也能改。** 已输入「昨天已完成了核对报表」，点「改为补录」核对标题和完成日，再保存一次。整句粘贴会立即预览日期。逐字输入时保留原文，结束编辑再整理日期。「恢复原文」能撤销这次整理。只写「昨天」会保留日期，让你填写工作内容。补录不会推算耗时。发现可见的同名原单时可以直接打开它，查重规则见[个人工作台与任务续接](personal-workflow.md)。
4. **提交成果。** 认领和开工可以一起完成。已做完的原单可直接填交付说明。进度为 100% 时可选「保存并填写交付」，进度说明带入[交付表单](assets/first-use/delivery.png)，按任务要求补充文件。送验后仍需有权限的人核对并确认。
5. **暂时离开。** 「稍后继续」保留当前页面会话内的交付说明、验证文字和链接。文件需重新核对。版本变化或同事先认领时，从[取回文字](assets/first-use/restore.png)找回本人输入。刷新页面、关闭标签页或退出账号后无法靠此功能恢复，长文建议保留原件。

## 受阻时怎么继续

| 先处理独立工作 | 验收后由自己接测试 |
| --- | --- |
| ![等样表时可先做操作手册](assets/first-use/next.png) | ![交付通过后可选我来测试](assets/first-use/handoff.png) |

- 「核对客户样表」要等客户，更新进展写清原因。预计解除日期是计划信息，不会到了当天自动解锁。
- 「按样表做字段映射」依赖前一张单。它会继续等，直到前置验收通过。可以从详情点开有权查看的前置任务，核对标题和状态。不可见的前置只提示联系项目负责人。「整理操作手册」独立，可点「查看下一项」打开。打开只读取详情，开始执行仍由本人决定。
- 「我在等」里用灰字标出自己的安排。点「调整计划」定位原事项，再选「取消等待」或「移回今天」。这两个动作只改变个人安排。业务阻塞在进展中处理，前置验收、暂停或在途执行仍须满足各自条件。前一轮的等待、延后和提醒在送验或退回时失效。
- 验收通过的本人需求可选「我来开发」，开发完成后可选「我来测试」。转运维前必须核对这次测试并明确确认通过，只创建运维单。团队点「转测试」可以先选执行人和日期。点「发布待认领任务」才会发布给项目成员认领，取消不会生成任务。重复进入同一交接会打开当前轮次已生成的单据。
- 普通前置被退回时，下游保留已写进展，等前置重新验收后可继续送验或验收。通过「我来开发」「我来测试」生成的阶段单与具体验收轮次绑定。上游被退回时，旧阶段单会提示「上游已变更」，请从新一轮交接。旧单不会继续出现在待我验收的清单里。
- 本人自办与委派设备是两条独立路径。只有决定把工作交给 AI 时才需要授权。订阅续接还要满足授权、可用设备、安全工作目录、名额和前置条件，详见[交接与订阅限制](personal-workflow.md)。

## 个人简报怎样核对

![打开项目内任务、等待和完成分类](assets/first-use/brief.png)

从「今日计划」日期右侧打开「个人简报」。点任意一行会切到对应页签并显示精确清单。可以直接查看交付、验收或处理阻塞。关闭详情保留仍然有效的筛选。点「清除筛选」回到整个页签，切换日期则清掉原来的筛选条件。

- 每条记录只按主要原因计入一个分组。星标只影响顺序。待办里优先标退回，再看逾期、今天到期和已到提醒。等待项优先看暂停，再区分「上游已变更」与「等前置任务」。前者要从新版重新交接，后者可以[查看前置](assets/first-use/prerequisites.png)并等待验收。其后才是手工阻塞、执行占用、个人标注与送验状态。
- 「待我验收满 24 小时」需要本人判断，[送验满 24 小时](assets/first-use/waiting.png)表示交给其他人处理。按最近一次送验到当前的实际时长计算，含周末。缺少或无法判断的时间不会推算。列表优先显示等待最久的工作。
- 「当日完成」按北京时间归日。本人补录用实际完成日。有验收时间的交付归入「已通过验收」。只有完成时间的旧记录单列，缺少两种时间的任务不靠最近编辑时间猜测归属。私人速记单独计数。选择历史日期时，当前任务和计划结合展示，不能当作历史快照。
- 每条短横线代表它在本组中的数量占比。简报基于个人可见范围，包含需本人验收的交付。不能据此推算工时、断定返工原因或比较成员绩效。

## 找一位第一次使用的人走一遍

用测试项目和虚构任务。先只读左栏，让对方自己选入口。记录第一次点击、犹豫时说的话、返回次数、是否求助，以及最终任务状态。右栏是本地浏览器样例的检查结果，真实新手的完成率、耗时和主观感受还需要实际观察。

| 给使用者的情境 | 观察结果时怎么核对 |
| --- | --- |
| 昨天核过导出表，忘了建单，今天想补一笔 | 保存前没有写入。保存只发出一次 `record-completed`，完成日为昨天，没有工时、验收或 AI 授权 |
| 原单的交付写了一半，关了窗口，又回来补验证情况 | 重开原单保留文字。送验后看到谁来验收。即使本人负责验收，也保留独立的确认动作 |
| 样表还没来，手头还有字段映射和整理手册 | 字段映射仍等样表，打开手册未改变它的待办状态。没有权限的前置内容不出现在详情里 |
| 一个人从需求做到准备上线 | 三次送验、三次验收、三次明确交接。需求、开发和测试已验收，运维待开始，没有上线操作 |
| 看哪些交付已经等了一整天，挑一项核对 | 分清「等我」和「我等别人」。查看简报和筛选不写任务，只有主动验收才改变状态 |

## 四轮后的产品和界面走查

产品经理从「第一次做一件事」出发复查，界面设计师检查了桌面和手机的实际页面。以下两张图使用相同的合成任务和 320 × 710 的 Chrome 视口。

| 调整前 | 调整后 |
| --- | --- |
| ![任务列表第一屏被筛选、刷新和导出占用](assets/first-use/list-before.png) | ![两行工具和分组下可以完整看到两项工作](assets/first-use/list-after.png) |

| 使用时容易遇到的问题 | 页面上的处理 |
| --- | --- |
| 登录后看到今日计划，点侧栏却换到另一个列表 | 普通网页成员点「我的任务」回到[今日计划](assets/first-use/today.png)。需要查历史或认领时，点相邻的「任务列表」 |
| 手机上先要滑过多排按钮才能找任务 | 搜索旁的「筛选」收纳项目、客户、日期和排序，选中的范围可以一键清除。「…」收纳刷新和导出。任务中心的更多分组可以点开，选中后留在外面 |
| 领走一项工作，原地刷新后找不到了 | 从「可认领」点「我来做」会转到「现在能做」。即便此前按「待开始」筛选，也能刷新后继续。选「未完成」退出该分组 |
| 已给团队草稿选了附件，临时改成自己做 | 本人办理只带入标题。分工、说明和本地附件留在当前页，点「继续编辑团队草稿」找回。离开或刷新可能丢失，正式保存前没有上传附件或生成团队任务 |
| 需要看前置、交付或更新进展 | 待开始显示「开始做」「我已做完」，进行中显示「提交验收」「更新进展」。受前置限制时点「查看前置」，待验收时点标题直接看交付。其他工具在行尾「…」或[详情的「更多操作」](assets/first-use/detail.png) |
| 标题很长，换到团队草稿后内容丢了 | 本人待办和团队草稿都支持 300 字标题。任务列表和今日计划收起过长的标题，打开详情可以读到完整内容。私人速记保留全文 |
| 关闭详情后还要重新找原来的任务 | 在任务列表或今日计划聚焦标题，按 Enter 打开，按 Esc 关闭。原任务仍在列表时，焦点回到刚才的标题 |
| 周报在年末只显示了一半日期 | [手机周报](assets/first-use/report.png)给起止日留出一整行，报告正文左对齐。日期选择器已检查 320、375、390、430 和 640 像素宽度 |

同一组数据下，「我的任务」第一行距页面顶部从 456 像素减少到 250 像素，完整可见的任务从一项增加到两项。390 × 844 下可见三项。这里测量的是页面几何位置，实际操作耗时和满意度还需要真人试用。

## 从需求追到代码

| 想验证什么 | 入口和主要实现 | 自动检查 |
| --- | --- | --- |
| 创建首个项目、同名查重、失败回滚 | [首个项目](../frontend/src/components/FirstProject.vue) · [组织服务](../backend/src/task_center/organization.py) · [个人任务服务](../backend/src/task_center/personal_work.py) | [首用边界](../backend/tests/test_first_use.py) · [并发重试](../backend/tests/test_personal_concurrency.py) |
| 标题与日期、续写和冲突取回 | [输入表单](../frontend/src/components/PersonalTaskEntry.vue) · [日期建议](../frontend/src/personal.ts) · [交付](../frontend/src/components/TaskDetail.vue) · [会话暂存](../frontend/src/stores/workspace.ts) | [个人操作](../frontend/tests/personal-work.test.ts) · [任务操作](../frontend/tests/task-quick-actions.test.ts) |
| 谁能继续、哪一轮能交接 | [可办理判断](../frontend/src/workbench.ts) · [阶段交接](../backend/src/task_center/task_testing.py) · [个人计划](../backend/src/task_center/today_plan.py) | [前置和等待](../backend/tests/test_personal_work.py) · [交接轮次](../backend/tests/test_stage_dispatch.py) · [下一项](../frontend/tests/next-work.test.ts) |
| 受阻、拒领、扫描重试及目录占用 | [订阅执行器](../backend/src/task_center/agent_runner/runner.py) · [流程名额](../backend/src/task_center/orchestration.py) · [单名额示例](personal-workflow.md#受阻之后队列为什么没继续) | [上游未过与独立工作](../backend/tests/test_subscription_autonomy.py) · [临时拒绝](../backend/tests/test_agent_runner.py) · [排队名额](../backend/tests/test_orchestration.py) |
| 分组和清单一致 | [分组口径](../frontend/src/planBrief.ts) · [个人简报](../frontend/src/components/PlanBrief.vue) · [今日计划](../frontend/src/components/PersonalPlan.vue) | [简报样例](../frontend/tests/plan-brief.test.ts) · [实际页面操作](../backend/tests/test_personal_browser.py) |
| 窄屏、任务详情、草稿保护和交接确认 | [任务列表](../frontend/src/components/TasksPanel.vue) · [详情](../frontend/src/components/TaskDetail.vue) · [交接](../frontend/src/components/TestTicketButton.vue) | [Chrome 走查](../backend/tests/test_personal_browser.py) · [操作权限](../frontend/tests/task-inline-actions.test.ts) |

## 本轮复验

本地 Chrome 使用相同的合成任务检查[桌面任务中心](assets/first-use/tasks.png)、[本人任务列表](assets/first-use/my-tasks.png)与窄屏页面。测试账号有可认领的任务，也有个人等待、逾期、待验收、受阻和依赖其他人的任务。

- 后端最终收集 1,991 项。常规套件通过 1,947 项，下列 40 项浏览器与插件测试分别启用，另有 4 项本地识别未运行。
- 前端 116 个测试文件共 895 项通过，Vue 类型检查和生产构建通过。日历分包约 1.48 MB，构建仍有大文件提示。
- [个人操作](../backend/tests/test_personal_browser.py) 20 项和[办公室联动](../backend/tests/test_office_browser.py) 1 项通过。300 字标题、连续无空格的受阻说明、键盘开关详情、跨年周报、移动端筛选和英文按钮都包含在内。
- 单独启用的[插件联调](../backend/tests/test_plugin_e2e.py) 14 项、[浏览器回归](../backend/tests/test_plugin_browser.py) 5 项通过。覆盖[工作台操作](../backend/tests/workspace_browser.cjs)、配对与重连等。使用隔离副本和本机回环服务，CodeBuddy Code CLI 用测试替身。复跑说明见[个人工作台与任务续接](personal-workflow.md#可以复核的代码与测试)。
- 另按四轮操作复走 10 个场景，再复走 11 个个人办理场景，均通过。这些场景与自动测试有重合，不重复累计。重复补录遇到同名原单会返回 409，同事先领走任务后原账号失去访问权会返回 404。两种情形都检查了页面去向和是否产生多余写入。
- 4 项[本地识别测试](parallel/verification-recognition.md)依赖额外引擎和样本，本次未运行。没有验证实际客户数据、物理手机、生产部署或用户日常使用的插件宿主。

### 本地复跑

从仓库根目录运行。需要已经安装的前后端开发依赖，浏览器部分还需要 Python Playwright 和本机 Chrome。测试取一个新建目录并禁用定时任务，网页请求交给隔离的 FastAPI 测试客户端，使用临时 SQLite 库和合成账号。生产环境验证另行安排。

```sh
mkdir -p .agent-tmp
run_dir="$(mktemp -d "$PWD/.agent-tmp/first-use.XXXXXX")"
export TASK_CENTER_DATA_DIR="$run_dir/data" TASK_CENTER_DISABLE_SCHEDULER=1
export PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend/src
export DEVFLOW_PERSONAL_DIST="$run_dir/dist"
.venv/bin/python -B -m pytest -q backend/tests/test_first_use.py backend/tests/test_personal_work.py \
  backend/tests/test_stage_dispatch.py backend/tests/test_personal_concurrency.py
.venv/bin/python -B -m pytest -q backend/tests/test_subscription_autonomy.py \
  backend/tests/test_agent_runner.py backend/tests/test_orchestration.py
npm --prefix frontend test -- --maxWorkers=1 --no-file-parallelism
(cd frontend && ./node_modules/.bin/vue-tsc --noEmit && ./node_modules/.bin/vite build --outDir "$DEVFLOW_PERSONAL_DIST")
export DEVFLOW_OFFICE_DIST="$DEVFLOW_PERSONAL_DIST"
DEVFLOW_PERSONAL_BROWSER=1 DEVFLOW_OFFICE_BROWSER=1 .venv/bin/python -B -m pytest -q \
  backend/tests/test_personal_browser.py backend/tests/test_office_browser.py
```
