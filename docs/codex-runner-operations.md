# Codex 本机任务调度操作说明

日期：2026-12-11。状态：本机已启用扫描定时任务和租约监督服务；已通过真实 MCP 领取任务并在指定 Codex 项目创建会话，完整开发至送验闭环尚未验收。

设计背景见 [第三方智能体对接方案](external-agent-integration.md)，实施范围见 [实施计划](superpowers/plans/2026-12-11-codex-runner.md)。

迁移更新：原本机调度现已暂停，平台目标改为105；以后通过 [个人订阅与Skill](agent-subscription.md) 按各自账户和Key接入。下文保留原本机接入与恢复记录，不代表当前仍在执行。

## 1. 当前运行方式

- 平台用户：罗章成。独立凭证名称为“Codex 本机任务执行器（罗章成）”，凭证 ID 为 `47ece122-d255-4ef6-9b21-61135cb04301`。
- 凭证为永久有效模式，可在平台「系统设置 → 在线 MCP」立即吊销或轮换；当前仅授权已配置本机工作区的“数据治理平台”，并不扩大到组织所有项目。
- Key 明文保存在仓库根 `.keys/codex-runner.agent-key`，权限 `0600`；目录权限 `0700` 且被 Git 忽略。不要把该文件作为附件上传或复制进提示词、日志。
- 当前平台 MCP 为 `http://192.168.1.105:8000/mcp`，105为本人已确认的内网例外；其他远程地址要求HTTPS。
- 每30分钟扫描不归属业务项目，采用heartbeat固定绑定本人唯一projectless调度会话，每次唤醒复用同一会话，Runner命令以workdir指定个人订阅控制目录。当前定时任务 ID 为 `25ad769d-d50b-416e-880f-4488f995c10c`，固定会话为 `01a26449-6b5e-7092-aaee-7ec51db404b8`；重新订阅保留这两个ID，不重复创建。旧cron在客户端已不可访问，本次按现有订阅意图重新注册并核验唯一heartbeat。
- 真正开发任务的会话由 `create_thread` 创建，必须显式传入任务映射的 `projectId` 和 `environment:{type:"local"}`；当前对应 Codex 项目 `data-governance-platform`，ID 为 `d7d4b423-5eb3-4e2b-8d09-52be726914f3`。
- 开发会话标题只显示任务功能说明，不拼接任务编号；任务ID、run_id和真实threadId仍用于内部绑定和回填。
- 轻量 Python 监督服务每分钟执行 `supervise`；续租不调用模型，状态回报按距离上次回报的时间计算，每 30 分钟一次。平台状态同步由监督和扫描负责，开发会话不调用progress。

本机必须开机且平台可达；每30分钟扫描需要 Codex 桌面运行，监督服务作为用户 LaunchAgent 在用户登录后运行。电脑休眠时不能保证每30分钟扫描或半小时回报；恢复后重新核对租约，不使用过期租约执行。

## 2. 文件与配置

| 路径 | 用途 |
| --- | --- |
| `scripts/codex_runner.py` | 可复用命令入口，所有业务操作通过 MCP |
| `backend/src/task_center/agent_runner/` | 调度、目录核对、持久化、租约和成果提交 |
| `scripts/codex_supervisor.py` | 不调用模型的监督循环及 macOS plist 生成 |
| `.agent-tmp/codex-runner/config.json` | 本机 URL、凭证文件引用、用户、项目映射和状态目录；权限 `0600` |
| `.agent-tmp/codex-runner/state/state.json` | 活动任务、租约、请求意图、防重、仓库隔离及恢复历史 |
| `.agent-tmp/codex-runner/state/last-scan.json` | 最近一次扫描响应，用于审计；不得据此自动重复派发 |
| `.agent-tmp/codex-runner/supervisor-health.json` | 最近监督时间、PID、是否成功及异常数 |
| `.agent-tmp/codex-runner/supervisor.*.log` | 用户监督服务 stdout/stderr |
| `~/Library/LaunchAgents/com.devflow.codex-supervisor.plist` | 本机监督服务配置，无 Key 明文 |

本机配置和运行记录均不提交 Git。`state.json` 是恢复依据，虽位于约定运行目录也不得当作可随意删除的临时文件；备份时连同配置及独立密钥一并受控保留。启动路径、项目路径和配置中的路径均使用绝对路径，避免计划任务继承错误工作目录。

配置结构示例（占位值须替换，不含 Key）：

```json
{
  "mcp_url": "https://<平台域名>/mcp",
  "user_id": "<罗章成在该平台的用户ID>",
  "token_file": "/absolute/path/.keys/codex-runner.agent-key",
  "state_dir": "/absolute/path/.agent-tmp/codex-runner/state",
  "controller_directory": "/absolute/path/devflow-subscription/personal/<本人身份目录>",
  "controller_project_id": null,
  "max_parallel_tasks": 1,
  "max_runtime_seconds": 14400,
  "projects": {
    "<平台项目ID>": {
      "directory": "/absolute/path/project-repository",
      "codex_project_id": "<该目录对应的Codex项目ID>"
    }
  }
}
```

客户端输出和权限边界以当前安装版本为准。当前环境使用官方 MCP SDK 2.x，协议连接、工具调用和结构化错误均经真实服务及隔离 ASGI 环境核对。

## 3. 扫描和新会话

1. 扫描器完整读取获授权草稿与待办的全部分页，不自动发布草稿，不认领未分配任务，不执行远程人工处理任务。
2. 待办须属于罗章成本人，并具备 `claim_task` 动作。当前列表也可能返回协作任务，因此不能仅凭列表可见就执行。
3. 对比 `execution_context.local_directory` 与本机项目映射；检查为仓库根目录、origin 相同、客户分支相同，并要求启动时工作区干净。分支为空时沿用已确认仓库分支，不擅自切换。
4. 先持久化请求，再原子领取租约；成功后将记录标为待派发并隔离仓库，返回唯一一次 `dispatches`。
5. 扫描会话核对 Codex 项目列表，用派发中指定的 `target`、`title`、`prompt` 新建会话，再用真实 `threadId` 执行 `attach`。
6. 新会话先执行 `check`，绑定真实 `CODEX_THREAD_ID` 和当前目录，取得任务快照；在每轮命令批次及提交、送验前再次检查。

会话创建结果不确定时，不自动重复 `create_thread`。记录为 `dispatch_uncertain`、超时、丢租约或阻塞时保持仓库隔离，人工确认旧会话与命令停止后才能恢复。首期每仓库串行，默认全局并发也是 1。

## 4. 命令

以下命令的工作目录均为仓库根；需要先按 [README](../README.md) 准备 `.venv` 依赖。平台 MCP 访问及中央状态写入若受会话沙箱限制，按现有审批机制申请对应命令所需权限，禁止关闭沙箱。

新任务会话的 `check` 会锁定并写入中央状态；中央状态不在目标项目可写根时，应在首次执行前申请命令访问权限。`LOCAL_PERMISSION_DENIED`（旧版 `PermissionError`）是本地访问失败，输出 `stage` 和 `errno` 便于定位，不表示平台撤销授权，不据此轮换Key、block或recover。客户端审批通过后重跑原命令，check成功才继续。审批范围应限定执行器Python、Runner脚本和本人 `--config` 参数，不采用宽泛解释器前缀或关闭沙箱。

停止规则只约束授权检查、租约、任务状态与真实业务阻塞。补丁格式、编译、测试等可修正工具错误由执行会话自行修复和复验，每轮仍先check；不能因一次补丁校验失败就释放租约、隔离任务并要求人工重新授权。已经隔离的旧任务保持原恢复流程，维护者确认旧会话和命令停止后再recover、扫描重新派发。

```bash
# 本地状态，不调用模型或读取业务数据库
.venv/bin/python scripts/codex_runner.py --config .agent-tmp/codex-runner/config.json status

# 只读核验可见任务，不领取
.venv/bin/python scripts/codex_runner.py --config .agent-tmp/codex-runner/config.json inspect

# 完整扫描，可能领取并返回一次性会话派发
.venv/bin/python scripts/codex_runner.py --config .agent-tmp/codex-runner/config.json scan

# 检查活动任务、续租、到期回报；不创建会话
.venv/bin/python scripts/codex_runner.py --config .agent-tmp/codex-runner/config.json supervise
```

新会话开场只显示任务信息，执行规则统一由devflow-task-worker技能提供。新会话使用本地交接协议：先用 `devflow_worker.py --assignment <项目内assignment.json>` 只读检查任务与授权，再完成开发、验证和本地提交，最后原子写入同目录result.json。状态同步、材料预取、附件上传和平台送验全部交给定时程序，不要求开发会话读取Key或写中央状态。检查点每分钟复核、最多120秒有效；材料读取失败不领取，过大的材料拆为独立文本。工作区须忽略 `.agent-tmp/`，不接受软链。

以下旧命令仅用于维护及兼容旧运行任务，不再放入新开发会话提示词；任务相关命令仍须在任务指定目录运行，不能在另一个项目复制执行。

```text
<Python绝对路径> <codex_runner.py绝对路径> --config <配置绝对路径> check --task <任务ID> --run <执行ID>
<Python绝对路径> <codex_runner.py绝对路径> --config <配置绝对路径> progress --task <任务ID> --run <执行ID> --progress 60 --note "已完成实现，正在执行回归"
<Python绝对路径> <codex_runner.py绝对路径> --config <配置绝对路径> read-file --task <任务ID> --run <执行ID> --file-id <获授权材料ID>
<Python绝对路径> <codex_runner.py绝对路径> --config <配置绝对路径> upload --task <任务ID> --run <执行ID> --file <项目内文件绝对路径>
<Python绝对路径> <codex_runner.py绝对路径> --config <配置绝对路径> submit --task <任务ID> --run <执行ID> --evidence <证据JSON绝对路径>
```

`CODEX_THREAD_ID` 自动读取；环境没有该变量时传入 `--thread <当前真实会话ID>`，不同会话 ID 不能接管同一执行。文件上传仅接受当前项目内、非空且不超过 20 MiB 的文件，使用同源受控 PUT；文本材料必须出现在获授权文件索引中。

送验证据至少包含真实存在且为当前 HEAD 的新提交 SHA、交付摘要、测试说明和至少两轮有效验证记录；工作区必须干净，不能创建空提交冒充产出。`verification_rounds` 每项包含 `command`、`exit_code:0` 和实际 `result`。Runner 校验结构及 Git 事实；测试命令执行的真实性仍由会话如实记录与人工验收保证。

成功 `submit_result` 后状态为 `pending_review`，结束续租。人工退回可执行状态后重新领取并创建下一次执行会话；首期不自动恢复旧桌面会话，原 thread ID 保留供人工查阅。Git 默认只本地提交，不自动推送、部署或验收。平台业务变更仅通过 Runner/MCP，缺少动作报告阻塞，不能转用浏览器、人类登录会话、普通 REST 或数据库绕过接口限制。

## 5. 隔离与恢复

`status` 可查看 `lost`、`blocked`、`dispatch_uncertain` 及其任务/执行 ID。网络超时保留原请求和参数，由监督以相同 ID 重放，不能删除意图或换 ID 重复提交。

确认旧会话停止且所有长命令已结束后，订阅维护者在配置的controller_directory执行：

```bash
.venv/bin/python scripts/codex_runner.py --config .agent-tmp/codex-runner/config.json recover \
  --task <任务ID> --run <执行ID> --confirm-worker-stopped
```

该命令先重放未确认的写请求，必要时释放自己的有效租约，再将旧执行完整归档到 `history` 后解除隔离，下次扫描可重新评估。不确定的网络错误仍拒绝恢复；明确撤权或任务已不可见时，允许在人工确认停止后只归档本地记录，不重新取得访问权。

桌面线程目前没有由 Runner 强制终止的接口。`check` 失败后会话必须停止后续命令；已经启动的命令不能保证立即中断，因此保持仓库隔离。不要使用“恢复”绕过尚在运行的进程。

## 6. 监督服务和停止

查看监督状态：

```bash
launchctl print gui/$(id -u)/com.devflow.codex-supervisor
cat .agent-tmp/codex-runner/supervisor-health.json
```

重新生成监督配置（仅生成，不自动替换已加载服务）：

```bash
.venv/bin/python scripts/codex_supervisor.py --config .agent-tmp/codex-runner/config.json --print-plist \
  > .agent-tmp/codex-runner/com.devflow.codex-supervisor.plist
plutil -lint .agent-tmp/codex-runner/com.devflow.codex-supervisor.plist
```

停止时先在 Codex「Scheduled」暂停半小时扫描，再停止/等待在途任务。仍有租约时由订阅维护者通过Runner回报并释放；确认命令结束后再处理隔离。最后停用监督服务：

```bash
launchctl bootout gui/$(id -u)/com.devflow.codex-supervisor
```

需要登录后也不再启动时，另移除本人 LaunchAgents 下对应的 plist；不要删除其他服务。监督进程退出或机器重启后，任务及请求记录仍在，不能直接清空后重新开会话。

## 7. 迁移到远程平台

平台服务器与本地执行器分别部署。只将任务平台迁到远程时：

1. 暂停扫描，等待/停止在途任务并保存状态，备份平台数据库、附件及 Runner 配置/密钥。
2. 将平台升级到含相同 MCP 工具及工作区能力的版本，配置 HTTPS、Host/Origin 允许名单与访问控制。
3. 修改本机配置的 `mcp_url`；迁移保留用户、项目和凭证数据库时，ID 可以沿用，否则在目标平台重新创建凭证并重新绑定，不将旧执行记录用于另一个平台。
4. 保留本机项目目录与 Codex 项目映射。远程服务器上的路径不替代开发机路径；在本地通过 `inspect` 验证范围后恢复监督与扫描。

若将执行器本身也迁到服务器，还需要服务器上的代码目录、Codex 登录、运行账户及调度器。`codex_supervisor.py` 可作为服务进程运行，但当前自动新会话传输依赖本机 Codex 桌面工具；服务器纯 CLI/无桌面适配器尚未实现，不能只复制 plist 就宣称支持无桌面无人值守执行。

## 8. 验证记录及限制

2026-12-11 已验证：

- 创建罗章成独立 Key；通过真实 MCP 读取项目、任务、工作区，未记录明文。
- 分支不符时拒绝领取；用户调整后平台与本机均为 `master`，工作区干净，领取任务 `IMP-7be6b97cfc68-795`。
- 在指定 `data-governance-platform` 项目创建真实桌面会话 `01a26424-1ac8-7211-b450-cce2f19b01c9` 并登记防重状态。
- 用户 LaunchAgent 已加载，监督健康记录成功；五分钟扫描定时任务已创建并回读本机配置，状态 ACTIVE，执行环境 local，`cwds` 为当前仓库根目录。
- Runner 测试覆盖正常、边界、异常环境、并发/幂等、权限、状态与兼容；执行器及相关 MCP 回归合计 97 项通过。
- 全后端最终复跑 485 项通过。首轮文件预览测试曾因 `X-Frame-Options` 不符失败，该模块为其他并行改动，本次未修改；最终结果以新一轮日志为准。
- 真实任务随后在新会话中通过浏览器直接改为 `accepted`、100%，未形成代码提交及测试证据。该行为没有遵循 MCP 操作路径，不能算自动开发闭环验收；Runner 观察到任务结束后停止该次执行并保留仓库隔离，等待确认旧会话命令结束后按恢复流程归档。后续派发提示词已明确禁止转用浏览器等途径替代 MCP。

未验证：真实任务完整开发、代码提交、附件和最终送验；真实运行满半小时的周期回报（已用可控时钟自动测试）；机器休眠恢复及远程平台部署。本文不把新建会话或测试通过等同于任务验收完成。

### 测试维度与后续现场验证

| 维度 | 已覆盖示例 |
| --- | --- |
| 主流程 | 显式项目派发、Git 提交事实核对、送验进入待验收 |
| 边界 | 分页、30 分钟边界、租约剩余 5 分钟、无效提交 |
| 异常输入 | 错误目录、错误 run ID、错误线程、未列出文件 |
| 异常环境 | MCP 超时、撤权、上传处理、监督进程状态 |
| 并发与幂等 | 文件锁、重复扫描、同仓库串行、同 ID 请求重放 |
| 权限 | 非本人/未分配/远程任务不执行、Key 权限、HTTPS 要求 |
| 状态流转 | 取消失租停止、隔离、人工恢复、送验重放保留待验收 |
| 兼容与回归 | 官方 SDK 真实协议连接及原有后端 485 项回归；无业务表结构变化，无需迁移 |

后续现场验证用合成任务：由罗章成发布到已配置项目，准备干净工作区和明确验收标准，等待五分钟内出现指定项目会话；要求会话完成实际修改、两轮验证、本地提交及 MCP 送验，预期为 `pending_review`，由人工核对 SHA/附件后验收。长任务另外等待满 30 分钟核对周期回报；机器休眠恢复及远程 URL 切换分别在停用扫描、保存状态后单独验证。本次尚未执行这些完整现场场景。

## 确认停止后的同任务续作（2026-12-14）

旧会话及命令已由本人确认全部停止时，可由固定调度会话恢复running、blocked、lost或派发不确定记录。存在未完成代码时使用下列命令，保留原文件，不清理工作区：

```bash
<执行器Python> scripts/codex_runner.py --config <本人配置> recover \
  --task <任务ID> --run <原run_id> --confirm-worker-stopped --preserve-worktree
```

命令在个人controller_directory运行。它核对同任务、同人工需求、同项目/分支/remote/HEAD和完整工作区字节指纹，归档原运行并释放本人原租约；下次scan重新校验后仅向同任务交接。全文件流式快照最多10000文件、256MiB，assignment仍受2MiB上限约束；超限或任何变化均拒绝，不自动清理。完成仍要求新真实提交、干净工作区与至少两轮验证。其他脏工作区不能借此派发新任务。

扫描与恢复始终复用个人唯一固定调度会话；只有实际开发任务新建项目会话。新开发会话标题只写功能说明，开场只写任务业务信息，执行协议从devflow-task-worker技能读取。
