# Codex 本机任务调度操作说明

先按[个人任务订阅](agent-subscription.md)校验并安装本人订阅。以下以 macOS 或 Linux、Python 3.12 及以上、Git 和默认技能目录为例。接入协议见[第三方智能体对接方案](external-agent-integration.md)和 [MCP 接口契约](mcp-contract.md)。

## 三个执行角色

| 角色 | 运行位置 | 职责 |
| --- | --- | --- |
| 固定调度会话 | 本人唯一的无项目会话，Runner 在 `controller_directory` 执行 | 每 30 分钟扫描，任务完成时额外扫描，核对成果并送验，领取任务，创建和绑定开发会话 |
| 租约监督服务 | 能访问个人配置和本机代码的用户进程 | 约每分钟复核授权、续租、检查本地成果和更新授权检查点，每 30 分钟按实际情况回报进度，无需调用模型 |
| 开发会话 | 按个人工作区精确匹配的本机项目 | 读取已授权的本地任务单，开发、验证、中文 Git 本地提交并写成果文件 |

客户端需要保持运行并能访问平台。电脑休眠或离线可能导致检查点或租约过期。恢复连接后先复核任务状态。监督脚本不会创建开发会话，纯服务器部署还需适配相应的调度器和项目会话工具。

## 安装执行环境

安装脚本返回 `installed`、`config` 和 `schedule`。以下命令在客户端同一终端依次运行。若安装时传了 `--home`，把 `skills_home` 改成那个技能父目录。保留 `.subscription.json` 和个人配置，避免在终端打印密钥。

```bash
umask 077
skills_home="$HOME/.agents/skills"
root="$skills_home/devflow-subscription"
config=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["config"])' "$root/.subscription.json")
controller=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["controller_directory"])' "$config")
python3 -m venv "$root/runtime/.venv"
runner_python="$root/runtime/.venv/bin/python"
"$runner_python" -m pip install -r "$root/runtime/requirements.txt"
"$runner_python" -c 'import mcp'
python3 "$root/scripts/install_worker_skill.py" \
  --source "$root/worker-skill" --skills-home "$skills_home"
```

开发技能安装器注册 `devflow-task-worker`，在 `CODEX_HOME` 下的 `AGENTS.md` 中维护仅对「任务来源：DevFlow」开场生效的入口。默认使用 `~/.codex`，也可传 `--codex-home`。修改前会备份已有规则，业务项目的 `AGENTS.md` 不受影响。更换已有开发技能版本时须保证所属订阅空闲，并核对其他安装没有共用正在运行的技能。

## 个人文件

以下路径均从实际安装记录或个人配置读取。配置、状态、运行日志和任务材料只保存在受控的个人目录中，不提交 Git。备份时将密钥与普通配置分开保管。

| 位置 | 内容 |
| --- | --- |
| `$root/.subscription.json` | 订阅来源、安装包散列值、个人配置与调度文件位置 |
| `$controller/config.json` | 个人身份、密钥文件引用、MCP 地址、暂停选择、并发上限和 `state_dir` |
| `$controller/schedule.json` | 调度描述，注册后另保存实际 `automation_id` 和 `targetThreadId` |
| `<state_dir>/state.json` | 当前任务、租约、未决请求、隔离、恢复上下文及历史 |
| `<state_dir>/runner.lock` | 扫描、监督、恢复和更新共用的互斥锁 |
| `<state_dir>/last-scan.json` | 最近一次扫描响应，供核对输出丢失的情况，禁止据此自动重新派发 |
| `$controller/supervisor-health.json` | 监督进程最近一次检查的时间、PID、结果、错误码与问题数 |
| `$controller/supervisor.stdout.log`、`supervisor.stderr.log` | macOS 用户服务的标准输出和错误日志 |
| `<目标仓库>/.agent-tmp/devflow/<run_id>/` | `assignment.json`、`control.json`、独立材料和 `result.json` |

首次安装的个人配置默认 `paused: false`、`worker_handoff: true`、`max_parallel_tasks: 6`、`max_runtime_seconds: 14400`。独立文档与说明任务可在各自的输出目录并行，修改代码的任务在本订阅内串行。未解除隔离的记录保护原目录，其他目录仍可使用空闲名额。上限可按个人需要设置为 1 至 6。Git 仓库中，执行器仅在空的交接目录内创建忽略规则，不改根目录配置。交接路径不能有软链接或越出项目。

## 检查状态与注册调度

下列函数供调度或维护会话使用。若打开了新终端，先按上文恢复 `root`、`runner_python`、`config`、`controller` 的值。在项目无关的控制目录执行 `scan` 和 `recover`，工作目录不符会返回 `CONTROLLER_PROJECT_MISMATCH`。

```bash
devflow_runner() (
  cd "$controller" || exit 1
  "$runner_python" "$root/runtime/scripts/codex_runner.py" --config "$config" "$@"
)
devflow_runner status
devflow_runner inspect
```

`status` 只读本地状态，仍会检查配置、密钥文件和状态锁。`inspect` 可在订阅暂停时访问平台，读取个人资料与可见任务，不领取。输出可能包含项目路径或任务内容，只在受控环境查看。

1. 核对 `schedule.json`，通过客户端调度工具查重。先按已保存的 `automation_id` 查找，再按订阅来源、账户和固定会话核对。出现多个匹配时先排查，避免同时启用。
2. 采用 `kind: heartbeat`、`destination: local`、`FREQ=MINUTELY;INTERVAL=30` 和本地执行环境。固定绑定唯一的无项目调度会话。已有 `targetThreadId` 时复用，仅在确认尚无该会话时创建一次。
3. 首次注册直接启用，重新订阅保留原启停偏好。保存真实调度 ID 和会话 ID，回读客户端实际目标、频率、提示词和启停状态。每次唤醒在同一会话继续。更新订阅时同步开发技能和原调度，保留未要求改变的偏好。
4. 恢复已暂停订阅时，先取得本人授权，核对平台、账户和个人工作区，将个人配置的 `paused` 改为 `false`，移除本人 `state_dir` 下的 `PAUSED` 标记（如有）。启动并核对监督服务，最后启用半小时扫描并回读。无法维持监督时保持暂停。

## 监督服务与暂停

在 macOS 上生成并检查用户服务描述。服务标签会按个人凭证派生，必须以生成文件中的 `Label` 为准。以下命令只生成候选配置并校验。

```bash
plist="$controller/supervisor.plist"
"$runner_python" "$root/runtime/scripts/codex_supervisor.py" \
  --config "$config" --print-plist > "$plist"
plutil -lint "$plist"
label=$(python3 -c 'import plistlib,sys; print(plistlib.load(open(sys.argv[1],"rb"))["Label"])' "$plist")
domain="gui/$(id -u)"
launchctl print "$domain/$label"
```

首次安装时查询不到已加载服务属于预期情况。确认该标签属于本人、同名服务尚未加载且用户已授权启用后，再注册。若已有同名配置，请先核对并备份，避免覆盖其他实例。

```bash
mkdir -p "$HOME/Library/LaunchAgents"
service="$HOME/Library/LaunchAgents/$label.plist"
install -m 600 "$plist" "$service"
launchctl bootstrap "$domain" "$service"
launchctl print "$domain/$label"
cat "$controller/supervisor-health.json"
```

首次启动后等待一轮检查，再核对 `checked_at` 是否更新、`ok` 是否为真以及 `issue_count`。Linux 可用用户服务运行 `"$runner_python" "$root/runtime/scripts/codex_supervisor.py" --config "$config"`，工作目录取 `controller_directory`。脚本自带约一分钟间隔的循环，不要再按分钟启动多个常驻进程。

暂停时先停用本人扫描调度，把个人配置改为 `paused: true` 或在本人 `state_dir` 下放置 `PAUSED` 标记。运行一次 `devflow_runner supervise`，让本地检查点明确停止授权，再关闭本人监督服务。macOS 使用 `launchctl bootout "$domain/$label"`。若需取消登录自启，将核实过的个人 plist 移出 `LaunchAgents`。检查原会话和长命令是否真的停止，保留状态与工作区。

暂停后 `scan` 返回空派发，`supervise` 不续租或回填，`attach`、`recover` 和业务写操作均会被拒绝。解除暂停要本人明确授权，并同时检查配置与标记。部署平台、更新技能或恢复网络都不能替代启用授权。

## 扫描、派发与成果

下列命令用于已启用订阅。`current-projects.json` 仅示例表示本轮 `list_projects` 的临时输入，实际调度直接传入标准输入，不保留本机项目清单。手动执行前先确认没有同轮调度正在处理。`supervise` 会访问平台、续租和核对成果。`scan` 还会送验已就绪的结果，并可能领取新任务。日常检查请使用 `status` 或 `inspect`。

```bash
devflow_runner supervise
devflow_runner scan --projects-stdin < "$controller/current-projects.json"
```

优先按派单时间处理指定给本机的任务。其余任务先处理退回，再处理普通任务，同组按优先级和交付日期排序。暂不可领取的任务不阻塞后续可执行任务，不中断在途任务。

确实缺少业务条件时，当前绑定的开发会话按[阻塞回执格式](../skills/devflow-task-worker/references/result.md)将原因传给 `scripts/context.py --blocked`，登记后停止改动。网络暂时中断时沿用原请求编号核对结果，不能当作明确拒领。

有效的完成和阻塞回执都会唤醒扫描。`blocked` 表示确认释放，`submitted` 表示已送验，两者分别核对。释放后独立任务可使用空闲名额，仍在等前置验收的任务继续等待。`waiting_for_recovery` 给出被挡的任务、占用它的任务及执行编号。遇到相同、嵌套或无法确定的目录，先按[隔离与恢复](#隔离与恢复)核实旧会话停机，再恢复原目录。不要把业务上的解除阻塞当成进程已停。

固定调度会话完成派发和绑定后运行 `devflow_runner wait-completion`。收到 `completion` 或 `periodic` 时重新读取本机项目，执行 `devflow_runner scan --completion --projects-stdin` 并处理返回的派发。没有新派发也要检查是否仍有任务在执行或送验。送验成功即可领取下一项，无需等待人工验收。详见[订阅、交付和退回](agent-subscription.md#订阅交付和退回)。

1. Runner 分页读取任务，核实当前用户是主执行人或共同执行人、任务为 `todo` 或 `in_progress`、`ai_execution_confirmed` 为真、`ai_instructions` 非空、`allowed_actions` 包含 `claim_task`，并排除远程人工和禁止智能体执行的任务。草稿不自动发布。
2. 从 `list_projects` 读取本机项目，将结果传入 `scan --projects-stdin`，按 `execution_context.local_directory` 匹配实际目录。若返回 `project_requests`，按[订阅说明](agent-subscription.md)打开对应目录并刷新项目列表，获得真实项目 ID 后再领取。代码任务核对仓库根、已登记的远端和分支。未指定分支时不自行切换。预取授权材料并检查任务单大小，材料读取失败时不领取。
3. 先持久化请求，再以预期任务版本领取 900 秒租约。剩余时间不超过 300 秒时监督尝试续租。仅处理本次响应的 `dispatches`。在客户端项目列表中核对目标目录与 `target.projectId`，仅对 `action=create` 使用本地环境创建单独开发会话。标题用 `dispatch.title`，开场只展示业务信息。对旧长提示词，可在目标项目根运行配套技能的 `scripts/context.py --render <任务单绝对路径>`。
4. 验收退回可用 `action=create` 直接新建本轮会话。获准向原会话发送消息时，`action=resume` 只允许复用上轮原会话，先核对项目和空闲状态，绑定本轮执行后再向原会话发送本次退回意见和任务要求。原会话忙碌或归档且尚未绑定时，用 `fresh-rework --task <任务ID> --run <执行ID> --thread <原会话ID>` 按原租约新建本轮会话。已绑定或发送结果未知时禁止重发。新会话创建成功后，由调度会话执行 `devflow_runner attach --task "$task_id" --run "$run_id" --thread "$thread_id"`。其中任务与执行 ID 来自本次派发，`thread_id` 来自客户端实际返回。绑定临时失败时重试同一组 ID，禁止重新创建开发会话。
5. 开发会话在项目根运行已安装的 `devflow-task-worker/scripts/context.py --wait 20`，按真实 `CODEX_THREAD_ID` 核对任务单和检查点。`THREAD_BINDING_PENDING` 时在原会话等待并重查，最多 15 分钟。检查点有效期不超过 120 秒且不晚于租约到期。每轮关键操作、测试和提交前重新检查。失效、撤权、暂停或不匹配时停止操作。
6. 开发会话遵循[开发技能](../skills/devflow-task-worker/SKILL.md)，按[成果格式](../skills/devflow-task-worker/references/result.md)用 `context.py --complete` 写入真实结果。开发会话不读密钥、不写中央状态、不直接访问平台。可修正的命令、补丁、编译及测试错误自行修复复验。真实阻塞才写 `blocked` 和具体原因。
7. 监督或扫描核对身份、当前需求摘要、工作区和提交。文档模式仅核验独立输出目录的附件、大小和散列，其他任务造成的工作区和 HEAD 变化不作为文档任务的进度或失败依据，文档任务自身禁止提交 Git。Git 提交须是当前 HEAD，相对起始版本有实际变化。开工前的改动按 `protected_paths` 保留，本轮结束时复核文件、索引及状态，拒绝夹带或改写这些改动。普通目录按 `changed_files` 核对本轮修改时间和摘要。验证按实际情况记录，提供多轮记录时以最后复验结果为准。附件最多 20 个，每个须在项目内且非空。文档任务须含 DOCX、XLSX 或 PPTX 原件，PDF 可按要求附加。这四类可超过 20 MiB，其他文件不能超过 20 MiB。执行器上传获准附件，监督或扫描通过 `submit_result` 送验后进入 `pending_review`，由人员验收。

新开发会话只走本地文件交接。旧执行记录使用的 `check`、`progress`、`read-file`、`upload`、`finish`、`submit` 等命令留作兼容，须按原任务、目录、执行和线程绑定使用。平台业务变更只走获准的 Runner/MCP 接口。不得用网页、人类账户、普通 REST 或数据库绕过权限，也不自动推送、部署或验收。

## 隔离与恢复

先查看 `devflow_runner status` 中的 `state`、`task_id`、`run_id`、`thread_id` 和 `last_error`。保留原工作目录、未决请求和历史。桌面线程及其已启动的命令需要单独核实是否停止。

| 现象 | 处理 |
| --- | --- |
| `LOCAL_PERMISSION_DENIED` | 根据 `stage` 和 `errno` 检查个人配置、状态锁、目录及网络访问。按客户端审批机制仅申请原命令所需权限，批准后重试原命令，不据此轮换密钥或解除隔离。 |
| `RUNNER_BUSY` | 等待持锁操作结束，再核对状态，不删除锁文件。 |
| `UNAUTHENTICATED`、`FORBIDDEN`、`PASSWORD_CHANGE_REQUIRED` | 核实本人身份、凭证有效期、授权范围与账户状态，使用平台允许的途径处理后再 `inspect`。 |
| 网络超时或未知写入结果 | 保留原请求意图，使用同一工具、`request_id` 和参数重放。先核对是否已经送验，避免重复交付。 |
| `dispatch_uncertain` | 先在客户端查找是否已创建对应会话。能确认真实线程且派发仍有效时绑定原线程，不确定时保留隔离。 |
| `lost`、`blocked`、超时或撤权 | 停止后续代码操作，确认旧会话、子进程和长命令都已退出，再决定是否归档恢复。 |

只有在本人已确认旧会话和命令停止后，才可由固定调度会话做恢复。若订阅处于暂停状态，先取得解除暂停的明确授权，恢复期间保持自动扫描停用。用状态中对应的两个 ID 替换以下占位值。

```bash
task_id='<任务ID>'
run_id='<原执行ID>'
devflow_runner recover --task "$task_id" --run "$run_id" --confirm-worker-stopped
```

普通恢复会先处理尚未确认的写请求，必要时释放匹配的本人租约，归档旧记录到 `history` 并解除隔离。允许处理 `running`、`blocked`、`lost`、`dispatch_uncertain`、`ready_to_submit`。已有待送验成果时优先核对送验状态。明确撤权时可在允许的条件下归档本地记录，恢复不能重新授予权限。网络结果仍不确定时保留原记录。

若有未完成改动且要继续**同一任务**，改用下面的命令。两种恢复方式只选择一种，普通恢复归档后无法再对原执行调用保留工作区的恢复。

```bash
devflow_runner recover --task "$task_id" --run "$run_id" \
  --confirm-worker-stopped --preserve-worktree
```

执行器核对同一任务、人工授权、需求、目录、分支、远端、起始 HEAD 和工作区字节指纹。指纹覆盖受 Git 跟踪的文件和未被忽略的未跟踪文件，上限 10,000 个文件、256 MiB，任务单另受 2 MiB 限制。下次扫描重新核验后才可交接给同一任务的新会话。超限、内容或授权变化时停止，保留文件并查明原因，不清理工作区或改派给其他任务。

## 升级、迁移与验收

更新订阅前先核对未决请求、待送验和隔离记录，按[订阅更新说明](agent-subscription.md#6-更新与发布检查)更新原安装。迁移平台时先暂停扫描，确认在途任务与租约处理完毕，并分别备份平台数据库、附件及本地受控配置和状态。目标平台地址或凭证身份变化时采用独立安装，重新核对身份与授权，不复用旧平台的运行记录。远端平台路径不能替代本机代码路径。

远程默认使用 HTTPS。受信内网确需 HTTP 时，每次安装或升级都由操作人显式提供 `DEVFLOW_TRUSTED_HTTP_ORIGIN`，只匹配指定协议、私有 IP 和端口，不含路径。该选项不改变已安装的运行配置，详见[来源校验说明](agent-subscription.md#2-校验平台与订阅资源)。

在仓库根完成[开发环境准备](../README.md)后，可使用本地测试数据检查安装、扫描、任务交接、恢复与派发。以下命令只用于开发验证，不操作已安装的订阅。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/automation-tests" \
  PYTHONPATH=backend/src .venv/bin/python -m pytest -q \
  backend/tests/test_agent_subscription.py backend/tests/test_subscription_setup.py \
  backend/tests/test_agent_runner.py backend/tests/test_worker_handoff.py \
  backend/tests/test_worker_skill.py backend/tests/test_runner_resume.py \
  backend/tests/test_task_dispatch.py
npm --prefix frontend test -- automation.test.ts
```

现场验收请使用隔离项目与测试账户。先确认暂停时没有领取，再明确启用并观察下一轮扫描。检查只创建一个目标项目会话、实际产生新提交和验证记录、附件可核对、送验后处于待验收。对长任务另核对周期回报、暂停、失租与恢复。自动化测试通过不代表具体部署已完成这些现场检查。
