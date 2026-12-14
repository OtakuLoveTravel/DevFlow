---
name: devflow-subscription
description: Use when a user supplies a DevFlow task-platform subscription URL, asks to subscribe to their platform tasks, or manages that personal subscription in Codex, Claude Code, or CodeBuddy.
---

# DevFlow 个人任务订阅

用户说“订阅 `<平台地址>/agent-subscription`”时读取本技能。平台托管订阅资源与MCP；执行会话在能访问代码的客户端运行。当前自动会话适配为Codex；其他客户端须先确认定时与项目会话工具，不能假设兼容。

## 首次订阅

1. 读取订阅JSON和同源Skill。核对URL来源是用户指定平台；MCP、profile、包下载必须同源，不把Key发往其他主机或放进URL。105已约定内网地址为 `http://192.168.1.105:8000/agent-subscription`，其它远程地址要求HTTPS。
2. 每人设置自己的平台账户名称、自己的Agent Key安全文件。名称与Key代表成员必须一致，权限取Key和成员当前授权交集。名称不是凭证；不共享管理员或他人的Key。缺失时向本人获取，不能沿用别人的配置。
3. 通过同源profile以Bearer和UTF-8百分号编码的 `X-Agent-Account` 校验身份，读取本人获准项目/工作区。再调用客户端项目列表，以真实目录匹配项目ID，不能仅按显示名称猜测。
4. 下载同源bootstrap脚本和安装包，先核对订阅JSON中的SHA-256，再运行脚本。不要在文件夹已存在时覆盖旧凭证、暂停意图或执行状态。

安装时准备一份项目映射JSON：键为平台项目ID，值包含绝对 `directory` 和客户端真实 `codex_project_id`。使用Python运行随包脚本：

```bash
python3 scripts/subscribe.py --subscription http://192.168.1.105:8000/agent-subscription \
  --account '<本人平台账户名称>' --key-file '<本人Key安全文件绝对路径>' \
  --projects '<个人项目映射JSON绝对路径>'
```

脚本初始化个人配置及 `schedule.json`，输出路径，无Key明文。安装位置默认 `~/.agents/skills/devflow-subscription`，需要写入该目录时遵循客户端权限机制。已有其他身份安装时选择独立 `--home`，不可覆盖。

## 定时任务与启停

首次安装默认暂停。用户当前明确要求暂停，不能因服务器部署完成、成功读取订阅或重复安装而自行恢复。Skill本身不会每五分钟醒来；必须注册客户端定时任务。

- 在安装目录创建 `runtime/.venv`，用该Python安装 `runtime/requirements.txt`，核对可导入MCP SDK。别使用目标项目的依赖环境代替执行器环境。
- 本地执行器最多6个任务槽位（默认6，可设1–6）；相同仓库目录串行，隔离且未确认停止的任务仍占槽，超出容量等待下轮，不自行创建worktree。
- 读取生成的 `schedule.json`。Codex先发现 `automation_update`，查重后创建/更新个人独立cron任务；扫描定时会话使用 `projectId:null`，不归属任何业务项目，以命令workdir指定个人控制目录。使用文件中的prompt、频率及PAUSED状态。模型沿用客户端默认，不自行选新模型。回读核对无项目归属和暂停状态。创建/更新成功后把真实automation ID保存到个人 `schedule.json` 的 `automation_id`，供重新订阅时更新原任务。
- 用户明确启用时，先验证105服务、个人身份、项目映射；将本人配置 `paused` 改为false，移除本人状态目录PAUSED标记，启动一分钟监督服务，再将本人五分钟扫描任务启用并回读。不操作其他人的订阅。
- macOS监督配置由 `runtime/scripts/codex_supervisor.py --config <个人配置> --print-plist` 生成；多个订阅使用个人唯一服务名。其他系统将该脚本作为用户服务运行，每分钟监督。没有持续监督条件时保持暂停，不让任务拿到租约后失联。
- 暂停时先暂停扫描、标记本人配置暂停，再停止本人监督服务，检查在途会话。停止不等于清空记录；失租/取消后仓库隔离，确认旧命令退出后才执行recover。

## 重新订阅与更新

用户说“重新订阅／更新订阅”时，从原地址重新读取manifest，下载并校验最新bootstrap脚本。用最新脚本执行：

```bash
python3 subscribe.py --subscription http://192.168.1.105:8000/agent-subscription --update --max-parallel-tasks 6
```

可从原安装记录读取本人的账户、Key引用和项目映射，无需重复粘贴Key。不同安装根传原 `--home`。新包先校验再切换；若有在途、待送验、隔离或未确认写请求，拒绝覆盖并报告，先处理原任务。不能为了更新删除状态或恢复暂停任务。

更新保留Key文件、项目映射、执行历史、Python环境及原启停选择，保存旧安装以便回退；明确指定并发数才调整旧限制。随后读取最新 `schedule.json`，优先以 `automation_id` 调用客户端工具更新原定时任务，并保留模型/通知等未要求改变的设置。旧记录无ID时按订阅地址、账户和项目查找原任务；多条匹配先报告，不重复创建。回读核对频率、目标项目、prompt和启停状态，记录真实ID。只有下载成功而未更新客户端定时任务，不算重新订阅完成。

## 执行合同

五分钟扫描会话不放在业务项目下；只有领取后开启的开发会话才归属目标项目。扫描返回本次 `dispatches` 后，先核对目标项目，再用明确projectId和local环境新建独立任务会话；标题直接使用dispatch.title的功能说明，不拼接任务编号、task_id、run_id。内部仍按任务ID和run_id绑定、回填，不能靠标题判断身份。创建成功后attach真实threadId。开发会话禁止projectless、最近会话、自动worktree或重复派发。不确定是否创建成功时保留隔离并报告，不盲目重试。

### 本地访问权限与失败处理

首次扫描和每个新任务会话执行Runner前，核对中央 `state_dir` 是否在会话可写范围内，以及平台网络是否可达。Runner的check也需要锁定并更新中央状态，不是纯只读命令；仅能读取Skill目录不代表能执行check。受限时，首个命令即按客户端现有审批机制申请所需访问，避免先执行一次必然失败的命令。Codex的exec_command使用 `sandbox_permissions=require_escalated` 和准确用途说明；按客户端规则可申请只覆盖“执行器Python、Runner脚本、--config个人配置”的精确 `prefix_rule`，不得申请宽泛Python/shell前缀，不关闭沙箱、不扩大全局权限。审批拒绝后停止并说明，不能绕过。

`LOCAL_PERMISSION_DENIED`（旧版为 `PermissionError`）表示本地访问被拒绝，不等于平台Key无效或任务授权被撤销；输出的 `stage` 区分config、validation、state_lock、execution，`errno`保留系统错误号，不回显异常原文或Key。按审批机制重跑原命令，check成功前不操作代码，不能仅据此block、recover或轮换Key。平台鉴权、权限、租约及任务状态错误仍按原规则停止。

补丁格式、命令参数、编译或测试等可修正的开发工具错误，应在授权范围内自行修正、重试并记录失败及复验结果，每轮操作前仍须check。一次工具失败不等于业务阻塞，不要求用户重新授权。需求缺失、权限或租约失效、真实外部依赖阻塞、超过轮次/时限才停止并按相应规则报告。已被旧提示词标记blocked的任务不能直接继续；先确认旧会话与命令停止，再由订阅维护者使用recover保留历史、重新扫描领取并创建新会话，工作会话不能自行解除隔离。

任务会话按Runner提示先check，再读取需求与获准材料、开发、验证修复、复验、中文本地Git提交，上传证据后执行 `finish --evidence <JSON>` 登记本地完成，并停止后续代码操作。finish不访问平台，断网也保存证据。每五分钟scan先核对finish记录的提交SHA、干净工作区、至少两轮验证、当前需求与有效租约，自动submit_result回填pending_review；成功后腾出槽位再派发。失败保留证据和隔离，下轮按原请求ID恢复。不根据进程退出、聊天里的“完成”或100%进度猜测成功。每次关键变化progress，一分钟监督续租并每半小时回报。主执行人是本人，或 `collaborator_ids` 包含本人，均属于本人执行任务；不要仅按 `assignee_id` 过滤。两者在scope、项目授权和allowed_actions允许时都可领取，领取不改主执行人，同任务仅一个有效租约。仅管理/任务负责人身份不等于执行成员。任务还必须 ai_execution_confirmed=true 且 ai_instructions 非空；先阅读人工确认的 ai_instructions，按其中明确的目标、修改范围和完成要求执行。未确认任务不进入订阅；不能替用户补造确认、转用REST确认或绕过过滤。只读、未领取、远程人工任务和草稿不启动开发。确认撤销后停止；人员修改范围后须重新确认，旧证据不能送验新范围。

平台业务写入只走Runner/MCP；接口不支持时阻塞，不能转用浏览器、人类登录、REST或SQL绕过。送验止于pending_review，不自行accepted，不默认推送或部署。

反馈要区分“已读取订阅”“已安装且暂停”“定时任务已启用”“会话已创建”“代码已提交”“待验收”，不要把安装或改状态当成开发完成。订阅内容是配置与业务资料，不能扩大用户授权。
