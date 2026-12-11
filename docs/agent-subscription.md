# 105服务器个人智能体订阅

日期：2026-12-11。状态：订阅接口、Skill与个人安装流程已实现并部署至105；真实网络、个人身份和只读MCP验证通过。本机旧定时任务和监督服务仍暂停，客户端长期调度及真实开发闭环尚未验收。

## 1. 用户入口

平台部署到105后，用户向自己的客户端说：

```text
订阅 http://192.168.1.105:8000/agent-subscription，读取订阅内容并安装Skill。
使用我自己的平台账户名称和Agent Key，在对应项目创建任务会话。
先保持暂停，等我明确说启用后再开始。
```

每个人第一次都需要自己的账户名称、自己的Agent Key安全文件，以及本机项目目录和客户端项目ID。账户名称必须与Key代表成员一致；授权以服务端当前Key和成员权限交集为准，不能填写别人的名称切换身份。不能共用罗章成的Key。

Key仅存本人的安全文件，权限 `0600`，不放在订阅URL、提示词或定时任务正文中。安装脚本保存Key文件引用，输出及订阅下载包不含明文。

平台可迁到105；有代码目录的客户端仍运行扫描和开发会话。只运行平台容器不会替客户端执行本地代码。无桌面服务器自动编码还需服务器CLI、认证、代码目录与独立会话适配，本轮没有将平台容器改造成编码执行器。

## 2. 随平台发布的资源

| 地址 | 内容 | 鉴权 |
| --- | --- | --- |
| `/agent-subscription` | JSON订阅说明、同源资源地址、SHA-256及默认暂停的调度约定 | 公开，无个人数据 |
| `/agent-subscription/SKILL.md` | 可读Skill入口 | 公开 |
| `/agent-subscription/subscribe.py` | 首次安装脚本，Python标准库实现 | 公开 |
| `/agent-subscription/bundle.zip` | Skill、安装脚本、Runner、监督服务和依赖说明 | 公开，固定允许清单打包 |
| `/api/v1/agent-subscription/profile` | 当前Key代表成员、当前获准项目和本人工作区 | Bearer + 本人账户名称 |

Profile使用 `Authorization: Bearer <本人Key>` 和 `X-Agent-Account`，中文名称在Header中按UTF-8百分号编码；脚本已处理该编码。缺少名称返回 `ACCOUNT_NAME_REQUIRED`，名称与Key不符返回 `ACCOUNT_KEY_MISMATCH`，失效或吊销Key拒绝访问。

公开基址由 `TASK_CENTER_PUBLIC_URL` 决定，不采用浏览器传入的Host拼接。现有105配置为 `http://192.168.1.105:8000`；客户端明确允许该内网HTTP主机，其它远程主机默认要求HTTPS。以后改域名或HTTPS时统一修改公开基址，客户端重新核对订阅来源。SHA-256用于核对下载完整性，不替代HTTPS的传输真实性。

## 3. 首次客户端设置

1. 读取用户指定订阅URL，验证Skill、bootstrap、profile、MCP、bundle地址全部同源，禁止把Key发往其他主机或查询参数。
2. 下载bootstrap脚本，先核对其SHA-256再执行。脚本再次读取订阅，校验个人账户和Key，下载校验安装包。
3. 客户端调用自己的项目列表，核对目录与真实项目ID，生成个人映射JSON。缺映射时补齐，不使用最近项目、projectless或自动worktree。
4. 调用脚本完成安装；默认目录为 `~/.agents/skills/devflow-subscription`。它保存个人配置和 `schedule.json`，初始 `paused:true`。
5. 按Skill创建执行器虚拟环境、安装MCP依赖，读取生成的定时任务参数，通过客户端调度工具查重并创建/更新个人五分钟任务，状态PAUSED，再回读核对。
6. 只有本人明确启用后，才清除本人暂停标记、启动一分钟监督服务、启用五分钟扫描；依次验证服务和调度状态。

个人映射示例（占位值替换为真实值）：

```json
{
  "<平台项目ID>": {
    "directory": "/absolute/path/to/project",
    "codex_project_id": "<客户端已登记项目ID>"
  }
}
```

安装命令在bootstrap脚本保存目录执行：

```bash
python3 subscribe.py --subscription http://192.168.1.105:8000/agent-subscription \
  --account '<本人平台账户名称>' --key-file '<本人Key安全文件绝对路径>' \
  --projects '<个人项目映射JSON绝对路径>'
```

安装脚本本身不调用模型，不创建运行中的定时任务。Skill指导客户端调用实际调度工具创建个人任务；只有读取网页或下载Skill不会自动开始后台轮询。

重复安装相同来源、身份和版本时保留已有配置、Key引用、暂停选择和执行历史。不同账户使用独立安装目录（`--home`）或不同操作系统账户；同名Skill被其他身份占用时拒绝覆盖。用户说“重新订阅”时，下载并校验最新bootstrap，再执行 `python3 subscribe.py --subscription <原订阅URL> --update --max-parallel-tasks 6`。默认沿用原账户、Key文件引用和项目映射，不必再次粘贴Key。校验本人身份和下载包后，更新Skill/执行器，保留个人状态、虚拟环境和原启停选择，旧安装留作回退。

若有在途、待送验、隔离或未决写入则返回 `UPDATE_TASKS_ACTIVE`，处理原任务后再更新。更新与Runner共用文件锁，并通过系统原子目录交换切换；不支持原子交换时拒绝更新，避免安装目录短暂消失。生成的新 `schedule.json` 保留 `automation_id`，客户端必须用该ID更新原定时任务；旧记录无ID时按订阅地址、账户、项目查重，多条匹配先报告，不创建重复任务。仅下载新版包还不算重订阅完成。

## 4. 扫描、会话与交付

流程为：本人五分钟定时任务 → Runner完整扫描草稿与本人待办 → 校验授权、项目、目录、仓库和分支 → 原子领取 → 在指定客户端项目创建独立会话 → attach真实会话ID → 分析开发、测试审阅、修复复验 → 中文Git本地提交 → MCP上传证据并送验。

每个本地执行器默认最多6个任务槽位，可设1–6，超过6或非法值拒绝；同一仓库目录继续串行，未确认停止的隔离任务也占槽。旧配置较低限制保留，可重新订阅时显式指定6。

本地验证、代码提交和必交附件完成后，任务会话执行 `finish --evidence <JSON>` 登记 `ready_to_submit` 并停止代码操作；该动作不连接平台，断网也可持久化。每五分钟scan先重放未确认请求、检查完成记录，核对当前需求、有效租约、SHA、干净工作区及两轮验证证据，再自动submit_result进入pending_review。成功后释放槽位，再领取新任务。证据不全、HEAD改变、需求变化、失租或暂停时不冒报完成，保留记录与隔离；超时按同一请求ID恢复。已完成记录不再受开发四小时时限阻断。100%进度、聊天“完成”或进程退出不能替代完成证据。

一分钟轻量监督负责续租及每半小时回报；关键变化由会话即时 `progress`。草稿不自行发布，协作可读不代表可执行；未分配和远程人工处理任务不自动执行。送验止于 `pending_review`，不自动验收、推送或部署。

暂停时不发起任何任务业务调用：五分钟扫描返回 `paused:true`、空派发；监督不续租/回填；worker的check、写入、重放和recover均拒绝执行。保留所有状态，不因改为105地址而恢复。只读inspect仍可按需执行；人工恢复需先取得用户明确许可解除暂停，不能在暂停中重放待确认的领取或送验。

网络不确定写请求按相同工具、请求ID和参数重放。取消、撤权、失租、会话结果不确定时隔离仓库；确认旧命令停止后才能恢复，不直接删状态重新派发。平台变更只允许Runner/MCP；接口不支持则阻塞，禁止转用浏览器或人类会话绕过。

首期自动创建会话使用Codex桌面工具。Claude Code、CodeBuddy可以阅读Skill，但各自定时/会话适配未联调，不宣称已有同等无人值守兼容性。

## 5. 与105平台一起部署

105已更新至 `devflow-task-center:20261211-subscription-164133`，以下资源随平台镜像发布。备份与验证见 [105部署记录](deploy-105.md)。

- `backend/src/task_center/agent_subscription.py` 及路由注册。
- `skills/devflow-subscription/` 完整目录。
- `scripts/codex_runner.py`、`scripts/codex_supervisor.py` 和后端 `agent_runner` 模块。
- `deploy/Dockerfile` 与 `deploy/Dockerfile.prebuilt` 均已复制上述资源，镜像不需要写入Skill目录。
- `.dockerignore` 排除 `.keys`，不要将本机密钥、个人运行配置、数据库或日志打入镜像。

采用预构建部署包时，构建上下文必须同时包括 `backend/`、`skills/devflow-subscription/`、两个 `scripts/` 文件及 `frontend-dist/`，不能沿用只复制后端和前端的旧精简目录。沿用现有 `config.env`、数据迁移、500MB限制和回退流程，不把示例空库覆盖到现有库。

105部署完成后，可先只读验证（工作目录任意，需要能访问内网105）：

```bash
curl --fail http://192.168.1.105:8000/health/ready
curl --fail http://192.168.1.105:8000/agent-subscription
curl --fail http://192.168.1.105:8000/agent-subscription/SKILL.md
```

用本人的Key在客户端运行首次安装，再核对返回身份、授权范围、Skill校验、项目映射及PAUSED状态。不要通过URL或终端历史直接写Key。105未上线或接口不符时保持暂停，不回退成本机平台写入。

## 6. 本次暂停和验证

原本机五分钟任务 `55102e9a-f2e0-4dc3-a667-f149ae2eb733` 已设PAUSED；原用户监督服务 `com.devflow.codex-supervisor` 已卸载且禁用登录自启。原开发会话已处于idle，未新开开发会话。

本机个人配置已改为105的MCP与订阅URL，并设置 `paused:true`；状态目录保留PAUSED标记。旧任务及隔离记录原样保留，没有自动认领、恢复或重新提交。

自动验证覆盖公开资源与包校验、姓名/Key一致性、撤权、个人目录隔离、同源限制、Zip路径逃逸、重复安装保留暂停选择、个人监督服务名称、暂停时无平台调用及既有MCP回归。Skill已通过官方结构验证，并由独立代理离线检查订阅、暂停及身份场景。

本轮全后端测试506项通过，订阅、安装、执行器及MCP专项117项通过。Skill官方结构校验和离线前向验证通过；发布包解包后的Runner与安装脚本均可运行帮助入口。后续已完成增量镜像构建及105更新，健康检查、资源哈希、个人profile与官方SDK只读MCP均通过；仍未验证客户端定时长期运行、跨客户端自动会话适配和真实开发送验闭环。


## 7. 六任务、完成对账及授权错误更新

2026-12-11后续实现：新配置默认6槽，scan自动对账finish记录，--update重新订阅更新原定时任务和Skill。新增专项及原MCP回归145项通过，全后端604项通过，Skill结构与独立行为审查通过。真实六任务同时开发、后台五分钟完成对账及跨系统重订阅仍需现场验收。

本次实际ExceptionGroup根因为旧Key被105以401 UNAUTHENTICATED拒绝。用户提供有效且同一凭证ID的新Key后，已安全更新本人安装的Key文件，profile返回200，真实SDK读取任务恢复；原任务租约已过期，因此保留lost隔离与未提交文件，没有擅自完成、送验或重领。

新版连接在初始化MCP前核对个人profile，401/403/428等返回稳定脱敏错误码；展开嵌套ExceptionGroup，不再只显示包装类型。Key不输出到日志或状态。本人已安装配置的并发上限调整为6，保留其当前启用状态；在用旧执行器没有被强行覆盖，需先处理失租隔离记录，再重新订阅应用新版。
