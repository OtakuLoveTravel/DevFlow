# 安装、试用与维护

从[项目首页](../README.md)进入。以下命令在仓库根目录执行，默认使用 Bash。界面使用北京时间。开发机只需 Python 3.12 及以上、uv、Node.js 22.12 及以上和 npm。使用容器时，主机准备 Docker 与 Compose 即可。

## 第一次试用

发布镜像后，普通试用只需 Docker，使用 [README 的一条命令](../README.md#try-with-docker)。试用仅绑定回环地址，停机即清除私有临时数据库，后台调度关闭。正式部署不要使用此命令。首次发布前可以走下面的源码启动方式；它也适合开发者验证改动。

### 从源码试用

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DISABLE_SCHEDULER=1 \
  TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo/data" ./scripts/dev.sh
```

脚本按锁文件安装依赖，构建 Vue 前端，并启动一个同时提供页面和 API 的服务。首次下载依赖需要网络。打开 [本地首页](http://127.0.0.1:8000)，用 [演示账号](../README.md#本地体验)登录。端口已占用时在命令前加 `PORT=18000`，浏览器改用对应端口。

推荐先试这三个动作。

1. 点击「直接体验示例验收」，直达待验收的示例任务。
2. 核对 v1 退回意见与 v2 的验证证据，再由本人确认通过。
3. 打开示例团队周报，核对该任务已完成。此后可选连接 Codex，只读查询任务；无需在试用时输入模型密钥。

本地数据会保留。需要重置演示时，换一个新的空目录启动。仅将 `TASK_CENTER_SEED_DEMO` 改为 `0` 不会清理演示账号。请勿把体验环境开放给其他网络。

## 为自己的团队部署

### 配置和启动

首次部署请准备独立的空卷。仓库根目录尚未创建 `.env` 时，运行以下命令。

```bash
test -f .env || cp deploy/.env.example .env
chmod 600 .env
```

编辑 `.env`，按实际环境填写下列项。完整模板见 [deploy/.env.example](../deploy/.env.example)。

| 变量 | 用途 |
| --- | --- |
| `TASK_CENTER_SEED_DEMO` | 正式使用设为 `0` |
| `TASK_CENTER_ADMIN_EMAIL`、`TASK_CENTER_ADMIN_PASSWORD` | 空库首位管理员邮箱和至少 12 位的独立密码。已有用户时不会重置密码 |
| `TASK_CENTER_ADMIN_NAME` | 管理员显示名称 |
| `TASK_CENTER_PUBLIC_URL` | 浏览器和客户端使用的公开地址，例如 `https://tasks.example.org`，不带路径。仅本机体验可用 `http://127.0.0.1:8000` |
| `TASK_CENTER_DATA_DIR` | 源码运行时指定本地数据目录，Compose 已将持久卷挂到 `/data` |
| `TASK_CENTER_OFFICE_CITY` | 可选，指定[虚拟办公室的时区、日照与天气](office-floor.md#部署城市与天气)。留空时使用浏览器时区，不请求天气服务 |
| `TASK_CENTER_OFFICE_COUNTRY`、`TASK_CENTER_OFFICE_LOCATION` | 可选。国家代码用于缩小搜索范围，已知城市坐标和 IANA 时区时可直接指定位置 |
| `TASK_CENTER_OFFICE_WEATHER` | 默认 `on`。内网设 `off`，同时配置城市与位置可离线显示当地时间和日照 |
| `TASK_CENTER_OPEN_METEO_API_KEY` | 可选，仅在使用对应客户服务时由服务端读取。作为密钥保管 |
| `TASK_CENTER_MAX_FILE_BYTES`、`TASK_CENTER_MAX_STORAGE_BYTES` | 单文件与总存储上限，单位为字节。DOCX、XLSX、PPTX、PDF 不适用单文件上限，仍受总配额及安全校验限制 |

```bash
docker compose -f deploy/compose.yaml up -d --build
docker compose -f deploy/compose.yaml ps
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

等就绪接口返回 `UP` 后登录。默认只绑定主机回环地址。对其他成员提供访问时，通过 HTTPS 反向代理转发到该服务，配置同一公开地址。Dockerfile 在构建阶段安装前端依赖，运行阶段以非 root 用户启动。服务仅运行一个进程和一个本地 SQLite WAL 数据卷，不要将同一数据目录挂到多个实例或网络共享盘。

不使用容器时，填写同样的 `.env`，指定新的本地数据目录并执行 `./scripts/dev.sh`。正式环境不要在本地演示实例仍占用该数据目录时启动。

### 核对虚拟办公室

用管理员和普通成员分别打开「协作 → 虚拟办公室」，按各自可见的项目核对工位和任务。可以先对照[默认演示库截图](assets/ui/office-live-13425eaf7c.webp)熟悉页面。正式空库要先建立团队和项目，成员数量由实际授权决定。

如果调整了城市配置，重新创建读取 `.env` 的容器后，在「查找与记录」底部核对城市和时区。[配置示例和离线排查](office-floor.md#部署城市与天气)

### 建立第一个项目

1. 在「团队与项目」建立团队、成员和项目，分配管理与成员关系。确认项目授权团队和成员名单。[了解成员选择、只读角色与停用登录](organization-and-login.md)
2. 在「任务中心」选择项目、主责团队和任务类型，写清工作说明、完成要求和验收人，附上必要的输入材料。
3. 指定执行人或留空待认领，保存草稿并确认发布。成员可在「我的任务」开始执行、更新进度或报告阻塞。
4. 执行人提交成果与验证证据。验收人核对最新版本，通过或写明退回原因。需要时登记测试和上线。

### 常用项目和客户

项目和客户下拉框按本人最近创建的 100 条任务（含已保存草稿）排序。上次使用的选项排第一，其余按使用次数从多到少排列，次数相同时最近使用的优先。导入记录和回收站里的任务不参与统计。

新建任务或新建助手会话时，系统会带入最近一次的项目和客户。已指定筛选条件时，优先使用筛选值，再从匹配的历史任务补齐另一项。编辑和创建关联任务时保留原任务信息。全局筛选不会自动缩小查看范围。

## 按需接入

| 功能 | 配置与验证 |
| --- | --- |
| 任务和报告邮件 | 在系统设置中验证并授权发信账号，编辑团队或项目时[按姓名和邮箱选择发件人](organization-and-login.md#按姓名和邮箱选择发件人)。环境变量可用 `SMTP_HOST`、`SMTP_PORT`、`SMTP_SECURITY`、`SMTP_USERNAME`、`SMTP_FROM`、`SMTP_PASSWORD`。按需配置 SMTP 主机允许名单 |
| 收件邮箱 | 成员在「系统设置 → 我的账号」申请验证码并确认绑定。业务邮件不投递到演示邮箱。然后在[报告中心](weekly-mail-and-manual-refresh.md)自助订阅 |
| 智能助手 | 设置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 和可选的 `LLM_MODELS`，在「LLM 模型」核对允许的服务和模型。支持 OpenAI Responses、Anthropic Messages 和经配置的兼容 Chat Completions |
| 插件与订阅 | 在「插件与设备」配对后即可查任务。需要定时领取时，准备个人工作区和独立凭证，在「任务订阅 → 订阅设置」复制指令交给客户端。详见[插件配对](agent-plugins.md)和[任务订阅](agent-subscription.md) |

直接在系统中保存邮箱授权码时需要单独管理的 `TASK_CENTER_MAIL_MASTER_KEY`。源码环境完成依赖安装后，可在私有终端生成。主密钥与数据卷分开保管和备份，避免写入仓库、截图和日志。

```bash
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

智能助手提示模型访问被拒绝时，请在会话右上角选择已获网关授权的模型，再点「重试生成」。重试沿用原消息、附件和草稿，使用当前选择的供应商和模型。配置列表中的名称仍需获得模型网关授权。

## 个人工作区

「系统设置 → 个人工作区」按项目统计目录。只要本人保存了项目默认目录或任一客户专用目录，该项目就计为已配置一次。只有客户专用目录时，其他客户和未指定客户的任务仍需单独设置适用的目录。批量配置只更新填写的项目默认目录。

## 系统操作日志

组织管理员打开「系统设置 → 系统操作日志」，也可从「运行与备份」点击「查看操作日志」。按操作人、操作类型、任务编号或标题和日期组合查询。起止日期均含当天，使用北京时间。点击时间表头切换排序。姓名和任务标题按当前资料显示，保留用户填写的语言。日志只显示已记录的操作，清理后任务和任务时间线仍保留。

## 数据保留策略

组织管理员进入「系统设置 → 运行与备份 → 数据保留策略」。系统操作日志和未关联附件分别设置，默认永久保留。可选 30、90、180、365 天，或自定义 1 至 36500 天。保存满 24 小时后由后台调度首次检查，之后每天检查一次。缩短期限会影响已有数据，建议先备份并另存副本。

- 系统操作日志按事件时间计算，附件按上传时间计算。只清理超过期限、没有业务引用且校验通过的附件。任务、交付、会话、草稿、报告和导出仍在引用的材料继续保留。Excel 导入原件单独管理。
- 点击最新备份的附件数量可核对备份时的文件名、关联任务、文件大小和上传时间。一份附件关联多个任务仍只计一次。运行状态分别显示最新和全部登记应用备份的文件大小合计。
- 点击「手动清理」先预览数量和预计空间，确认后立即执行。除过期数据，还会在校验最新备份后清理可安全识别的旧应用备份。最新备份、外部副本、迁移和部署回退备份不在清理范围。范围变化时需要重新预览。
- 「清理历史」保留最近 100 条实际清理记录，包含手动、定期和备份替换。空间按附件和备份文件大小计算，删除系统操作日志后 SQLite 可复用页，不计入释放空间。启用前的清理不会补录。

## 升级和恢复

本轮源码在原有假期表增加类型和版本，在任务关联表记录派测轮次。已有数据库依序升级至 `0040`、`0041`。先按下文备份。插件版本、已核对的流程和适用范围见[本轮验证](parallel/verification-member-ux.md)。

### 离线镜像与 Windows

使用已有源码和 [Dockerfile](../deploy/Dockerfile) 在可信构建机制作镜像。将下面的示例版本替换为实际构建标识。镜像包包含代码，请保管在内部制品库。交付包只需镜像、[Compose 配置](../deploy/compose.image.yaml) 和配置示例，部署机另建自己的配置与密钥。

```bash
docker build -f deploy/Dockerfile -t devflow:local-20261216 .
docker image inspect devflow:local-20261216 --format '{{.Id}}'
docker image save --output devflow-image.tar devflow:local-20261216
```

Windows 使用 Docker Desktop 的 Linux 容器及 Compose，在交付目录以 PowerShell 运行。备份模块使用 Linux 文件锁。不要用原生 Windows Python 直接启动。首次部署在交付目录根创建 `.env`，参考上文，避免覆盖已配置的文件。

```powershell
docker image load --input .\devflow-image.tar
$env:DEVFLOW_IMAGE = 'devflow:local-20261216'
docker image inspect $env:DEVFLOW_IMAGE --format '{{.Id}}'
```

通过独立渠道核对镜像 ID 与构建机一致后，再执行以下命令。使用独立的项目名可以获得独立数据卷。升级前记录原项目名、镜像 ID、卷和密钥版本。不要在旧卷上试运行新版本。

```powershell
docker compose -p devflow-team -f deploy/compose.image.yaml config --quiet
docker compose -p devflow-team -f deploy/compose.image.yaml up -d
Invoke-RestMethod -Uri http://127.0.0.1:8000/health/ready
```

Linux 离线部署使用 `docker image load --input devflow-image.tar` 和 `export DEVFLOW_IMAGE=devflow:local-20261216`，其余 Compose 命令相同。该配置只使用已装入的镜像，在回环地址提供服务。内网开放前按上文配置反向代理及 HTTPS。

### 多恢复点与全量导出

组织管理员在「运行与备份 → 恢复点与升级自检」点击「自检并查看恢复点」。检查当前与目标数据库版本、预估空间、签名密钥文件。密钥检查只校验文件属性，必须另行核对历史公钥指纹。数据库迁移版本不能代替镜像版本。选 1～30 份，首次默认 3 份，创建时确认。新恢复点完成试恢复后，才轮换该列表的旧副本。含有额外文件或清单异常的副本会留在磁盘等待管理员核对。此处与下方的单份在线备份独立。点击某行「隔离试恢复」核对四类业务数据的数量和 SHA-256。试恢复自动清理临时卷。

全量业务导出包含数据库、已就绪附件和引用的导入原件，包括私有内容、密码摘要和可能存在的加密配置。限制访问、加密离线保存，单独保管清单 SHA-256、镜像和配套密钥。仅从可信实例取回备份。管理员在创建后、下一次轮换前复制整个目录到新的私有位置。将以下项目名、Compose 文件和编号替换为实际值。

```bash
POINT='替换为恢复点编号'
mkdir -m 700 ../devflow-private-export
docker compose -p devflow-team -f deploy/compose.image.yaml cp "task-center:/data/recovery/$POINT" "../devflow-private-export/$POINT"
```

### 隔离导入与升级演练

在匹配版本的 Linux 或 macOS 源码环境中安装后端依赖。目标必须是不存在的新目录。以下脚本只写隔离卷，拒绝摘要不符，不启动应用。去掉 `--upgrade` 可先在当前版本做等版导入。跨版本先在候选版本执行以下命令，发现业务摘要变化时停止并核对迁移。脚本会清除副本中的浏览器会话、验证码、OAuth 授权码和旧备份索引，停用外部凭证、租约、设备、活动源、消息规则、邮件账户和报告订阅，取消待处理派单及未发送邮件。保留业务记录，不会暂停原实例。

```bash
HASH='替换为另存的清单 SHA-256'
.venv/bin/python scripts/recovery.py "../devflow-private-export/$POINT" "../devflow-new-$POINT" --manifest-sha256 "$HASH" --upgrade
```

容器环境也可以从同一交付镜像运行脚本。将导出目录只读挂载，独立新卷挂为 `/data`。确保 UID 10001 对源文件只读、对新卷可写。以下命令不加载线上配置且禁用容器网络，输出位于新卷的 `restored` 子目录。每次演练使用不同卷名。

```bash
docker run --rm --network none --read-only --tmpfs /tmp \
  --mount "type=bind,src=$(cd ../devflow-private-export && pwd),dst=/export,readonly" \
  --mount "type=volume,src=devflow-drill-$POINT,dst=/data" \
  "$DEVFLOW_IMAGE" python scripts/recovery.py "/export/$POINT" /data/restored --manifest-sha256 "$HASH" --upgrade
```

在禁外联环境且不加载生产 SMTP、模型、执行器和外部存储配置的条件下验收。启动隔离副本时指定恢复后的实际数据目录，关闭演示并设 `TASK_CENTER_DISABLE_SCHEDULER=1`。验证成员、权限、任务、交付、附件、报告与审批记录，查看各类数量和摘要。对照备份后的离职、权限收缩、凭证吊销与已发送记录，补齐变更。检查 Codex、Claude Desktop、CodeBuddy 和 Cursor 的设备及项目范围，核对签名指纹后重新配对，逐项重新启用。确认邮件、执行任务和订阅不会重放后才能放开网络及调度。

正式切换前先停写、保留旧卷与旧镜像，补齐演练后数据，复核新卷挂载与备份时间。失败时停止新实例，回到配套旧镜像和旧卷，保留新卷调查；已产生的新写入须先核对。不要将旧应用直接连到新架构。

### 兼容原单份在线备份

1. 用组织管理员账号打开「系统设置 → 运行与备份」。点击「创建在线备份」保存数据库、附件和 Excel 导入原件。新备份校验并登记成功后才清理旧应用备份。创建失败时仍可使用上一份。
2. 页面只列出最新一份。选「隔离试恢复」，核对时间和备份 ID，点击「校验并试恢复」。试恢复会检查数据库完整性、外键、文件清单和哈希，在隔离目录还原数据，返回成员、项目、任务、报告快照、附件和导入原件数量，随后清理副本。正式服务继续使用当前数据。[查看操作界面](screenshots.md#如何验证备份)
3. 正式恢复前，核对备份时间之后的工作、账号开关、独立凭据、邮件投递和订阅，安排停服并保留原卷。按弹窗中的命令恢复到独立目录，确认后再切换。命令以源码项目根目录为起点，使用自定义数据目录或容器时要替换路径。恢复后的成员需要重新登录，旧邮箱验证码失效。

升级前如果需要保留多个时间点，请先把对应的 `backups/<备份ID>/` 整个目录复制到独立存储，并单独保存运行配置、密钥和所用版本。旧版已登记的多份应用备份会在下一次成功创建时统一清理。未登记目录、含清单外文件的目录、迁移前数据库快照和部署回退备份由管理员分别管理。

容器部署可将已生成的应用备份复制到独立存储。例如替换以下变量中的占位值。

```bash
BACKUP_ID='替换为备份编号'
BACKUP_ROOT='/path/to/private-backups'
docker compose -f deploy/compose.yaml cp "task-center:/data/backups/$BACKUP_ID" "$BACKUP_ROOT/"
```

恢复已另存的备份时，使用安装好 Python 依赖的源码环境，指定那一份备份的目录和新的目标目录。目标的上级目录需要有写入权限。以下路径请按实际位置替换。

```bash
.venv/bin/python scripts/restore.py "$BACKUP_ROOT/$BACKUP_ID" "../devflow-restored-$BACKUP_ID"
```

检查恢复结果和文件哈希。正式切换前停止目标服务，保留原卷并根据匹配版本选择恢复目录。使用独立网络环境检查登录、可见任务、附件和报告，防止副本触发生产邮件和订阅。不要让旧版本直接读写新架构的卷。详细步骤见[单容器维护与回退](deploy-105.md)。

## 开发和验证

开发时可在已有后端运行的情况下执行 `npm --prefix frontend run dev`，Vite 把本地 API 代理到 8000 端口。以下命令使用演示启动脚本安装好的依赖。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/tests/data" \
  PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests -q
npm --prefix frontend test
npm --prefix frontend run build
```

在本地演示服务运行且已安装 Chrome 的机器上，可以额外执行以下验收。它会在演示库内新建工单，使用两个演示账号进行派发、送验、退回、重新送验和验收。请使用独立演示目录。

```bash
TASK_CENTER_TEST_URL=http://127.0.0.1:8000 .venv/bin/python tests/e2e/smoke.py
```

若页面提示未构建，先检查前端构建结果和 Node 版本。若空库启动失败，优先核对演示开关、初始化邮箱和密码长度。若看不到某项目或团队报告，先检查成员、项目和管理权限。更多规则见[贡献指南](../CONTRIBUTING.md)。

## 开源镜像发布（维护者）

发布工作流在 `linux/amd64` 和 `linux/arm64` 分别验证独立示例库的启动与页面入口；仅指定版本标签（例如 `v0.1.0`）并通过两种架构验收后，才推送版本镜像和滚动的 `demo` 标签。手动重试使用已有标签，不覆盖已推送的版本镜像。首次发布时在 GHCR 核对镜像包公开可拉取（公开仓库不保证包可见性一致），在另一台机器以未登录身份复核 README 命令，再建立 GitHub Release 并附变更和验证边界。正式部署用经过验证的版本或摘要，不依赖滚动的 `demo` 标签。
