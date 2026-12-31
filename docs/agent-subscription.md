# DevFlow 个人任务订阅

本次执行器版本为 2.0.3，可在设备列表按版本核对。交互插件 2.1.14 单独更新，配对与订阅的授权各自保留。

本人完成工作时可在[我的任务](personal-workflow.md)直接认领、送验或补录，不需要订阅。本文仅适用于本人选择由 AI 自主执行的任务。受阻任务释放租约后会触发再扫描，依赖未满足或目录仍受保护的任务继续等待，详见[调度与隔离](codex-runner-operations.md#扫描派发与成果)。

要让本机定期领取任务，打开「插件与订阅 → 任务订阅 → 订阅设置」。如果只想在对话中查任务或处理一张任务，请看[插件配对](agent-plugins.md)和[Codex 单任务自动接力](agent-plugins.md#codex-单任务自动接力)。

**网页只提供指令。** 在客户端核对并发送后，首次配置会注册本机服务、启用定时任务并立即扫描。更新保留原来的启停状态。只有本人已授权、设备预检通过的任务才能领取，交付后等待验收人审核。

停用成员登录后，已有的 MCP 凭证仍按授权范围和有效期工作。需要停止客户端时，请吊销凭证或撤回项目授权。详见[账号与权限说明](organization-and-login.md)。

订阅绑定本人账号和所选智能体。项目目录取自「个人工作区」。下文使用示例地址 `https://tasks.example.org`，请替换为本人的平台地址。[分客户端安装步骤](../skills/devflow-subscription/SKILL.md)

| 客户端 | 工作目录 | 调度与启动 |
| --- | --- | --- |
| Codex 桌面端 | 按本机目录动态匹配或导入 | 固定会话心跳扫描，按项目创建开发会话 |
| Claude Code | 本地仓库 | 常驻服务运行 claude，按任务绑定独立会话 ID |
| CodeBuddy Code | 本地仓库 | 常驻服务运行 codebuddy，按任务分配独立进程和绑定号 |

两种 CLI 均通过标准输入接收任务，使用现有工具权限。手动 scan 返回 queued 后，在下一轮监督检查实际结果。安装 IDE 插件或下载订阅包后仍需配置运行环境、登录、核对权限并启动调度。CLI 进程交接由模拟客户端测试覆盖，真实账户和 Windows 现场启动需另行验证。

## 交付前审校

新版订阅包随开发技能提供[中英文审校指引](../skills/devflow-task-worker/references/delivery-review.md)，含 Humanizer-zh 和 Humanizer 的节选及许可。初交和返工时，执行会话在最终验证前检查文档、界面文字、交付说明和验证范围，阻塞时核对原因。审校不改动原始证据和机器字段，不需要另装插件或向外部润色服务发送材料。它依赖执行会话遵循指引，最终仍由人验收。

已安装的客户端需等在途任务结束后更新订阅。Codex 的开发技能目录及两种 CLI 的 `worker-skill` 目录应包含 `references/delivery-review.md`。新版自检发现文件缺失或为空时返回 `WORKER_SKILL_MISSING`，请核对订阅包并修复安装。

## 1. 在平台准备个人授权

进入「任务订阅 → 我执行」，按项目、客户筛选本人主执行或共同执行的在办任务。页面筛选不会改变本机扫描范围。切换范围后页面重新查询，也可手动刷新。任务详情和系统设置都提供入口。

1. 在「个人工作区」登记项目本机目录。客户有专用目录时优先使用。有 Git 仓库时使用仓库根目录，登记过远端或分支时核对本机配置。普通项目目录也可使用，无需初始化 Git。
2. 在「系统设置 → 订阅凭证」创建或核对本人的订阅凭证。选择「全部项目」可覆盖以后新增且本人有权访问的项目。指定项目的凭证保留原授权边界。把密钥保存在仓库外、仅本人可读的文件中。
3. 在「我执行」确认 AI 自主执行。可直接沿用任务描述和验收标准，必要时补充范围。本人确认只对本人有效。详见[任务 AI 自主执行确认](task-ai-confirmation.md)。
4. 打开「订阅设置」，选择客户端。核对首次扫描和费用说明，勾选确认后点「复制订阅指令」。换客户端或刷新后需要重新确认。没有地址时，请管理员核实 `TASK_CENTER_PUBLIC_URL`。

**授权项目留空会覆盖以后加入的项目。** 范围限于签发人和代表成员都有权访问的项目，撤回权限立即生效。手动选择项目后范围固定，即使选中当前全部项目也不会自动扩展。已有固定范围凭证不变。

在「权限与任务类型」核对同一份凭证的权限。完整流程需要 `tasks:read`、`tasks:claim`、`tasks:write` 和 `results:submit`。读取材料另需 `files:read`，上传交付文件另需 `files:write`。多份凭证的权限不能合并。插件配对和 OAuth 授权不计入后台凭证。

以 Codex 为例，复制的指令包含以下内容。只告诉客户端本机密钥文件的位置，勿在对话、命令参数、URL、定时任务或日志里粘贴密钥值。

```text
请用 Codex（--client codex）订阅 https://tasks.example.org/agent-subscription。
校验来源和安装包，核对本人账号、授权项目和本机目录。只使用独立的个人凭证文件。
首次订阅直接启用，注册本机服务并核验首轮扫描。已有订阅用原目录和 --update 更新，保留启停状态。
```

## 2. 校验平台与订阅资源

| 相对地址 | 用途 | 访问要求 |
| --- | --- | --- |
| `/agent-subscription` | 订阅清单、同源资源地址、SHA-256、调度约定 | 公开 |
| `/agent-subscription/SKILL.md` | 客户端操作说明 | 公开 |
| `/agent-subscription/subscribe.py` | Python 标准库安装脚本 | 公开 |
| `/agent-subscription/bundle.zip` | 订阅技能、开发技能、执行器、监督脚本和依赖清单 | 公开 |
| `/api/v1/agent-subscription/profile` | 本人身份、凭证授权项目及本人工作区 | 本人凭证、`tasks:read` 和账户名称 |
| `/mcp` | 任务读取、领取、续租、回报与送验 | 本人凭证及对应操作权限 |

远程平台默认使用 HTTPS。先确认域名和证书可信，再核对清单中的 `base_url`、`skill_url`、`bootstrap_url`、`bundle_url`、`profile_url` 和 `mcp_url` 与用户指定地址的协议、主机和端口相同。遇到重定向、来源不同或校验失败就停止。SHA-256 能发现下载内容与清单不一致，仍需通过 HTTPS 确认清单来源。

受信内网确需 HTTP 时，操作人须在客户端安装或升级时显式设置 `DEVFLOW_TRUSTED_HTTP_ORIGIN`。值只包含 HTTP 协议、私有 IP 字面量和端口，不带路径或末尾斜杠。安装器只放行完全匹配的来源，不接受域名或公网 IP 作为例外。此设置不改变已安装的运行配置。HTTP 不加密凭证或任务内容，请优先使用 HTTPS。

以下示例在一个新建的空目录执行，只下载公开资源。把 `base` 改为已确认的公开地址，保留末尾不带斜杠的形式。下载脚本和技能通过校验后再阅读并执行。安装脚本会在安装前再次核对安装包及包内技能的散列值。

```bash
set -eu
umask 077
base='https://tasks.example.org'
curl --fail --silent --show-error "$base/agent-subscription" -o subscription.json
curl --fail --silent --show-error "$base/agent-subscription/subscribe.py" -o subscribe.py
curl --fail --silent --show-error "$base/agent-subscription/SKILL.md" -o SKILL.md
python3 - "$base" <<'PY'
import hashlib, json, sys
from pathlib import Path

base = sys.argv[1]
manifest = json.loads(Path("subscription.json").read_bytes())
paths = {
    "base_url": "", "mcp_url": "/mcp", "profile_url": "/api/v1/agent-subscription/profile",
    "bootstrap_url": "/agent-subscription/subscribe.py", "skill_url": "/agent-subscription/SKILL.md",
    "bundle_url": "/agent-subscription/bundle.zip",
}
if manifest.get("schema_version") != 1 or any(manifest.get(k) != base + v for k, v in paths.items()):
    raise SystemExit("订阅版本或资源地址不匹配")
for name, field in [("subscribe.py", "bootstrap_sha256"), ("SKILL.md", "skill_sha256")]:
    if hashlib.sha256(Path(name).read_bytes()).hexdigest() != manifest.get(field):
        raise SystemExit(f"{name} 校验失败")
print("订阅清单、安装脚本和技能入口校验通过")
PY
```

## 3. 安装到智能体

将本人 Agent Key 存入仓库外的私有文件，文件权限设为 `0600`，父目录建议为 `0700`。安装脚本用 `Authorization: Bearer <本人凭证>` 和 `X-Agent-Account` 请求个人资料，并对账户名称做 UTF-8 百分号编码。缺少账户名称返回 `ACCOUNT_NAME_REQUIRED`，名称与凭证代表的成员不符返回 `ACCOUNT_KEY_MISMATCH`。换名字无法切换身份。

无须填写项目清单或提前在客户端逐个导入。旧版 `--projects` 文件只作为同目录缓存，客户端本轮返回的项目列表优先。授权范围由真实账号、凭证及任务执行关系决定。

在同一目录运行已校验的脚本。将账户名和文件路径换成本人的值。

```bash
python3 subscribe.py --subscription "$base/agent-subscription" \
  --account '<本人平台账户名称>' \
  --key-file "$HOME/.config/devflow/agent.key"
```

安装成功后，返回的 `installed`、`config` 和 `schedule` 分别指向安装目录、个人配置和调度描述。默认安装目录是 `~/.agents/skills/devflow-subscription`。配置只保存密钥文件引用。其他账户或平台请使用独立的 `--home` 技能父目录或独立系统账户，避免覆盖现有配置。

安装器使用 Python 3.12+，自动配置虚拟环境和依赖，检查 Git 工具、客户端及平台连接，按任务核对实际目录。macOS 注册 LaunchAgent，Windows 注册用户登录计划任务，使用虚拟环境中的 `pythonw.exe` 在后台运行监督程序。重新订阅时只迁移同一配置、同一工作目录和参数匹配的旧任务。每分钟的检查结果写入个人配置旁的 `supervisor-health.json`。Codex 由桌面客户端绑定唯一心跳并立即执行第一轮，CLI 服务直接消费扫描请求。见[统一安装和启用步骤](../skills/devflow-subscription/SKILL.md)。检查 `scripts/check_client.py` 输出，只有服务健康、调度配置齐全、最近 35 分钟内完成扫描且无扫描问题才返回 STARTUP_OK。仍须在客户端回读真实心跳。

## 在任务订阅页排查问题

1. 打开[我执行](assets/ui/subscription-26e4d06b34.webp)，先按「受阻」「已暂停」或「待补充」筛选。切换到「我创建」或「我验收」可从相应身份查看工作。
2. 从[订阅设置](assets/ui/subscription-settings-0cb1668227.webp)核对客户端、订阅凭证和目录。缺少个人授权时按页面提示补充。复制指令后仍需在所选客户端执行。
3. 在[执行进度](assets/ui/attention-42b6f6b102.webp)核对任务最近上报。若已经送验，可到[工位步骤回放](assets/ui/office-steps-0223c69c1e.webp)查实际送验和退回记录。

点击任务标题查看详情。「待补充」直接列出缺项，可从对应入口确认执行或登记目录。后台设备只列仍有有效凭证的设备。离线、暂停的有效设备保留在管理页。指定设备时只可选择满足这张任务的项目、类型及文件权限的在线设备。

## 4. 领取、交付与人工验收

1. **扫描本人获准执行的任务。** 本人为主执行人或在 `collaborator_ids` 中，且任务处于待开始或进行中、人工确认有效、说明非空、允许 `claim_task` 时，才可能领取。仅有管理权或负责人身份不能代替执行关系。草稿不自动发布，远程人工任务不启动开发。
2. **核对目录。** Codex 调度会话先读取 `list_projects`，通过标准输入传给 `scan --projects-stdin`。按本人登记的本机绝对路径查找项目，忽略同名和远程项目。缺失目录对应的客户端项目时返回 `project_requests`，macOS 用 `open -g -b com.openai.codex <目录>` 尝试在后台打开工作区。其他客户端按返回的目录打开本地项目。刷新列表后重新扫描，确认真实 ID 才领取。客户端要求信任目录或同一目录有多个 ID 时，保留任务等待核对，不占用租约。
3. **在指定项目开发并回报。** 固定调度会话每 30 分钟扫描，只有本次领取的任务才新建对应项目的开发会话。监督服务约每分钟复核授权与租约，每 30 分钟按实际观察回报进展。开发会话通过项目内任务单、授权检查点和成果文件交接。
4. **提交验收。** 执行会话在项目内用 `context.py --complete` 记录真实成果和验证说明。Git 项目修改代码需有本轮本地提交。开工前未提交的文件受保护，提交后会复核文件、暂存版本及状态。普通目录通过 `changed_files` 核对本轮改动，不上传源码。文档及独立说明任务无需提交 Git。监督复核后自动上传附件、送验，进入 `pending_review` 等待验收人审核。

「执行中」需要有效租约和领取后该凭证的进度回报。历史回报、进度 100% 或会话退出均不能证明当前仍在运行或已通过验收。客户端启停状态需在客户端核对。

原租约自然到期、原设备和凭证仍有效、任务范围未变且未被其他人接管时，订阅可自动续接原会话。暂停、撤权、人工接管、执行范围变化等导致的失效仍须停止。网络超时使用原请求编号重试。领取成功后尚未发出会话指令时可自动补发，已经发出且结果未知时先核实，避免重复开会话。

## 5. 页面接口与派发记录

`GET /api/v1/automation` 只查询登录人的候选任务、当前授权及回报，支持 `project_id`、`customer_id`、`team_id` 筛选。响应不含凭证值、租约 ID 或本机目录字段。网页不代理客户端领取、续租或送验。

`GET /api/v1/tasks/{task_id}/dispatch` 返回有权查看的任务投递摘要，包括动作、收件人姓名、状态、时间、次数和失败原因。地址、正文和主管操作留在通知队列。

- 草稿不发信。发布时没有主执行人则不群发。已指派时通知主执行人和共同执行人，改派通知新旧执行人，退回通知执行人，每次送验只通知验收人。
- 任务邮件以动作和任务标题为主题，正文列出项目、截止日期、下一步和任务链接，不附加任务编号。发布和改派给当前执行人时，正文还列出优先级、工作说明、交付要求、验收标准和必传附件提示，未填写的说明项自动略过。原执行人仅收到改派提醒。按动作、任务版本和收件成员去重。发送及人工重试前复核分工、任务阶段、交付版本、项目权限和发件路由。
- 缺少可用配置、地址未验证或使用演示地址时仅预览。修复配置后由主管在队列核对并重试。发送结果不确定时先核对，避免重复发信。「已发送」表示邮件服务器接受发送或人工已核对，无法证明收件人已读。

## 6. 更新与发布检查

重新订阅时，从原地址重新下载并校验最新版安装脚本。在同一下载目录执行 `python3 subscribe.py --subscription "$base/agent-subscription" --update`。自定义安装目录须传原 `--home`。更新沿用账户、密钥引用、状态、虚拟环境、并发上限和原启停选择。只有确需调整容量时才传 `--max-parallel-tasks`。

遇到 `RUNNER_BUSY` 时等待当前操作结束。遇到 `UPDATE_TASKS_ACTIVE` 时先核对在途、待送验、隔离任务和未决请求。更新需要系统支持原子目录交换，旧安装保留供回退。更新后同步配套开发技能，按 `schedule.json` 更新原客户端调度并回读，避免重复扫描。

平台维护者应显式配置无路径、无查询参数、无凭证的 `TASK_CENTER_PUBLIC_URL`。按[订阅资源打包实现](../backend/src/task_center/agent_subscription.py)检查构建上下文和最终镜像，至少应包含后端与 `agent_runner` 模块、`skills/devflow-subscription/`、`skills/devflow-task-worker/`、`scripts/codex_runner.py`、`scripts/codex_supervisor.py` 和 `scripts/devflow_worker.py`。预构建镜像另需 `frontend-dist/`。不要打包密钥、本机配置、业务数据或日志。

发布后先检查 `/health/ready`，再按第 2 节校验订阅资源。固定文件清单、内容和 ZIP 元数据不变时，重复下载的散列值应一致。随后用隔离账户验证个人授权、首次自动启用、暂停后更新、派发、提交证据和人工验收。服务健康与订阅可安装需要分别核验。更多接口细节见 [MCP 接口契约](mcp-contract.md)。

## Windows 原生 Codex 启动排查

在朋友本人的 Windows 用户下检查。浏览器能读取订阅清单，只能证明平台可达。个人安装记录、Python 环境、配套开发技能、监督进程和 Codex 心跳需分别确认。使用 Python 3.12+、Git for Windows 和 PowerShell。安装与更新见[订阅技能](../skills/devflow-subscription/SKILL.md)。

新版安装后可在 PowerShell 运行以下本地诊断。它只运行 status，不领取任务、不连接 MCP、不打印 Key。

```powershell
$r = Join-Path $HOME '.agents\skills\devflow-subscription'
py -3 -X utf8 "$r\scripts\check_client.py" --root $r
```

| 结果 | 下一步 |
| --- | --- |
| PYTHONW_MISSING | 核对 Windows Python 安装与虚拟环境中的 Scripts/pythonw.exe，修复后重新订阅 |
| INSTALL_RECORD_MISSING | 核对安装目录和当前 Windows 用户。只有网页订阅记录时须完成本机安装 |
| WINDOWS_INCOMPATIBLE_RUNNER | 老版 Runner 依赖 Unix fcntl。使用修复版安装器更新原订阅和心跳 |
| VENV_PYTHON_MISSING / RUNTIME_DEPENDENCY_MISSING | 检查 runtime\.venv\Scripts\python.exe，使用同一个解释器安装 runtime\requirements.txt |
| KEY_PERMISSIONS | 核对本人 Key 文件 NTFS 访问权限，不共享 Key，不用 chmod 伪造 Unix 权限 |
| SUPERVISOR_NOT_STARTED / SUPERVISOR_UNHEALTHY | 检查当前用户的监督任务和配置旁的 supervisor-health.json |
| STARTUP_OK_PAUSED | 本机启动正常，订阅处于暂停。按本人意图启用 |
| STARTUP_OK | 本地进程检查正常，另用 inspect 验证本人平台身份和网络 |

Windows 更新在持有本人状态锁且无在途任务时逐文件替换，保留个人状态和虚拟环境。若更新过程中意外断电，UPDATE_INCOMPLETE 会阻止扫描。重新运行对应的订阅或开发技能更新，完成后再验证原心跳。Windows 的计划任务只负责运行一分钟监督，半小时扫描仍使用同一个 Codex 心跳。

macOS 更新时，旧监督进程退出后，系统可能暂时无法注册同名服务。安装器只卸载一次，随后最多重试注册 5 次，累计等待 7.75 秒。仍报 `LAUNCH_AGENT_FAILED` 时，在原订阅目录运行 `runtime/.venv/bin/python scripts/setup_client.py`，核对服务和首轮扫描结果。

已在 macOS 测试分发包、命令生成、锁冲突、更新回滚、UTF-8 中文路径和离线升级。Windows 原生 NTFS 权限、计划任务和实际 Codex 会话启动仍待现场核验。

### Word 附件上传校验

DOCX 正文可以包含点击后打开的 HTTPS 超链接。平台只解析文档内容，不访问链接。外部图片、外部模板、本地文件链接、嵌入程序和宏仍会被拒绝。遇到 `FILE_REJECTED` 时，请检查文件类型、内容和外部引用。旧版执行器可能统一显示 `UPLOAD_HTTP_ERROR`，更新订阅客户端后可看到服务端错误码。

## 订阅、交付和退回

本地监督或等待进程约每分钟检查一次完成记录，不额外轮询平台队列。核验证据并送验成功后，任务进入 `pending_review`，同一轮即可领取下一项，无需等待人工验收。指定给本设备的任务按派单时间排序，其他任务沿用返工、优先级和截止日期的排序。暂停、证据不合格或送验失败时不会提前释放名额。

没有新任务可领时，只要仍有任务在执行或送验，调度会话就继续等待。全部空闲后才结束本轮，等待下一次 30 分钟定时扫描。同一份成果只触发一次成功补位，失败仍由后续扫描复核。

Codex 固定调度会话在绑定后运行 `wait-completion`，收到完成或周期到期信号后运行 `scan --completion --projects-stdin`，沿用原返工授权。等待过程中只读取本地状态，不持有状态锁。送验期间每 5 秒复核一次本地回执，避免在请求发出后、回执写入前误报空闲。完成本轮队列读取和补位后再清除送验信号。读取队列中断时保留信号，下一次扫描无需重复送验。Claude Code 和 CodeBuddy 由原监督进程执行。等待中断时仍由原定时扫描接手。已有安装需更新本机订阅包，Codex 还需按新的 `schedule.json` 更新原心跳提示词。

首次订阅注册唯一调度，立即扫描，之后按 30 分钟周期扫描。相同版本重新订阅会核对身份和包文件摘要。运行环境和最近扫描健康时跳过下载、安装及服务重启，保留原调度。发生变更时仍按原升级流程检查在途任务。

独立文档和说明任务各自使用 `.agent-tmp/devflow/<run_id>/artifacts`，不写共享源码或 Git。调度器核对附件大小和摘要后上传。修改代码的任务在同一订阅内串行执行，全部任务共用最多六个名额。

平台验收通过并核对交付 ID 后，Runner 将本地记录移入历史。固定调度会话和开发会话不自动删除。验收退回时，当前记录缺失可按任务、项目、交付记录和原会话绑定核对已解除隔离的历史，禁止按标题或最近会话猜测。已归档的会话保持归档。

## 指定依赖在送验后放行

默认情况下，前置任务通过验收后，订阅才可领取后续任务。管理员可为已核对的单批任务挂载只读 JSON 文件，将服务环境变量 `TASK_CENTER_SUBMISSION_GATE_FILE` 指向容器内的文件路径并重启服务。下例只允许指定项目的一条普通依赖提前放行。

```json
{"project_id":"project-id","edges":{"child-id":["parent-id"]}}
```

服务端同时核对项目、后续任务 ID、直接前置任务 ID、前置待验收状态和最新未评审的交付。归档材料不计入交付。多个前置必须逐条满足条件。未列入清单的关系、指定验收轮次的依赖和其他项目保持原规则。缺少配置或清单解析失败时仍要求验收。修改文件后须重启服务使新清单生效。

送验后，订阅在下一次扫描时按原有授权、设备、项目目录和并发限制领取。前置任务继续留在验收人的待验收列表。退回后重新检查后续任务的领取和提交条件，保留已经完成的工作。移除环境变量并重启可恢复默认规则。

用 `cd backend && ../.venv/bin/python -m pytest -q tests/test_submission_gate.py` 验证订阅范围、退回、再次送验和人工验收。

## 任务领取顺序

向 Codex 说「接任务」或「按顺序执行」时，插件先核对本人的订阅设备和任务授权。已有唯一可用的 Codex 订阅且拥有派发权限时，插件按指定顺序提交请求。排队后由原调度会话扫描、领取并新建项目会话。明确选择「在此对话领取」时，工作留在当前对话。查询、授权和提交已有成果都不会额外创建开发会话。

Runner 汇总所有分页后，优先按派单时间处理指定本机的任务。旧服务没有派单时间时，仍按退回、优先级和期限排序。其余任务先处理退回，再处理普通任务。各组按紧急、高、中、低排序，同级按交付日期从早到晚排列，未设置日期的排在同级最后。条件相同的任务保持平台返回顺序。

同一账号通过订阅或对话执行开发任务和缺陷时，平台按个人工作区核对有效租约，客户目录优先，缺省时使用项目目录。同一目录或父子目录有任务在执行时，其他代码任务等待下一轮扫描。领取前再次检查，避免两个会话同时写入。送验、释放或租约失效后可继续领取。独立文档和已完成成果的批量送验不占用开发目录。

## Codex 返工消息授权

普通扫描可自动为已确认的返工创建新会话。希望复用原会话时，本人可在固定调度会话明确授权。更换调度会话后不沿用旧授权。

> 在本订阅启用期间，直到我撤销授权，允许你将本人已确认且仍有执行权限的任务被退回后的最新调整要求，自动发送给同一项目中该任务上轮绑定的原开发会话。每轮只发一次，不向其他会话发送。遵守我对具体任务的暂停和禁止送验要求。

仅在上述消息授权有效且客户端允许时追加 `--resume-authorized`。未授权发送消息时无需等待，使用普通扫描。

已确认的任务被退回后，下一轮扫描核对执行人、凭证、当前目录、最新交付和退回意见。可复用原会话时返回 `action=resume`，否则按 `action=create` 启动本轮会话。原会话不可用且尚未绑定时，通过 `fresh-rework` 为本次执行改开新会话，沿用原租约。已绑定或消息发送结果不确定时禁止重复派发。新任务单携带退回意见和上轮交付摘要。修正并复验后再次送验。

文档任务交付要求如下。请交付可编辑的 Office 原件。说明书、手册和一般文档用 Word（.docx），数据表用 Excel（.xlsx），演示汇报用 PowerPoint（.pptx）。未指定格式时默认 Word。仅在明确要求时附加 PDF，不能只交 PDF。不要交付 Markdown（.md）、HTML、TXT 或 CSV。禁止仅修改后缀。首次派发及退回返工均包含交付要求。调度器先检查整批文件，格式不符返回 DOCUMENT_FORMAT_UNSUPPORTED，缺少可编辑原件返回 OFFICE_DOCUMENT_REQUIRED。Office 原件及 PDF 不受单文件 20 MiB 限制，仍需通过内容、解压安全和总存储配额检查。
