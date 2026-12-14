# 安装、试用与维护

从[项目首页](../README.md)进入。以下命令在仓库根目录执行，默认使用 Bash。界面使用北京时间。开发机只需 Python 3.12 及以上、uv、Node.js 22.12 及以上和 npm。使用容器时，主机准备 Docker 与 Compose 即可。

## 第一次试用

```bash
TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/demo/data" ./scripts/dev.sh
```

脚本按锁文件安装依赖，构建 Vue 前端，并启动一个同时提供页面和 API 的服务。首次下载依赖需要网络。打开 [本地首页](http://127.0.0.1:8000)，用 [演示账号](../README.md#本地体验)登录。端口已占用时在命令前加 `PORT=18000`，浏览器改用对应端口。

推荐先试这三个动作。

1. 用管理员登录，在「工作总览」点今天的日期。点击任务查看截止日期、负责人、进度和下一步。
2. 打开「任务中心」，筛选「已暂停」，点「继续任务」核对新起止日期。取消弹窗可以保留原状态。
3. 在「报告中心 → 团队报告」切换周报和月报。查看本期总结，点项目名称复核任务，当期报告会自动保存，点「导出 Word」下载。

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
| `TASK_CENTER_MAX_FILE_BYTES`、`TASK_CENTER_MAX_STORAGE_BYTES` | 单文件与存储上限，单位为字节 |

```bash
docker compose -f deploy/compose.yaml up -d --build
docker compose -f deploy/compose.yaml ps
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

等就绪接口返回 `UP` 后登录。默认只绑定主机回环地址。对其他成员提供访问时，通过 HTTPS 反向代理转发到该服务，配置同一公开地址。Dockerfile 在构建阶段安装前端依赖，运行阶段以非 root 用户启动。服务仅运行一个进程和一个本地 SQLite WAL 数据卷，不要将同一数据目录挂到多个实例或网络共享盘。

不使用容器时，填写同样的 `.env`，指定新的本地数据目录并执行 `./scripts/dev.sh`。正式环境不要在本地演示实例仍占用该数据目录时启动。

### 建立第一个项目

1. 在「团队与项目」建立团队、成员和项目，分配管理与成员关系。确认项目授权团队和成员名单。[了解成员选择、只读角色与停用登录](organization-and-login.md)
2. 在「任务中心」选择项目、主责团队和任务类型，写清工作说明、完成要求和验收人，附上必要的输入材料。
3. 指定执行人或留空待认领，保存草稿并确认发布。成员可在「我的任务」开始执行、登记工时、更新进度或报告阻塞。
4. 执行人提交成果与验证证据。验收人核对最新版本，通过或写明退回原因。需要时登记测试和上线。

## 按需接入

| 功能 | 配置与验证 |
| --- | --- |
| 任务和报告邮件 | 在系统设置中验证并授权发信账号，编辑团队或项目时[按姓名和邮箱选择发件人](organization-and-login.md#按姓名和邮箱选择发件人)。环境变量可用 `SMTP_HOST`、`SMTP_PORT`、`SMTP_SECURITY`、`SMTP_USERNAME`、`SMTP_FROM`、`SMTP_PASSWORD`。按需配置 SMTP 主机允许名单 |
| 收件邮箱 | 成员在「系统设置 → 我的账号」申请验证码并确认绑定。业务邮件不投递到演示邮箱。然后在[报告中心](weekly-mail-and-manual-refresh.md)自助订阅 |
| 智能助手 | 设置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 和可选的 `LLM_MODELS`，在「LLM 模型」核对允许的服务和模型。支持 OpenAI Responses、Anthropic Messages 和经配置的兼容 Chat Completions |
| 智能订阅 | 先在「个人工作区」映射项目，再在「在线 MCP」创建个人凭证。阅读[智能订阅指南](agent-subscription.md)，用自己的客户端启用。仅浏览网页不会启动编码任务 |

直接在系统中保存邮箱授权码时需要单独管理的 `TASK_CENTER_MAIL_MASTER_KEY`。源码环境完成依赖安装后，可在私有终端生成。主密钥与数据卷分开保管和备份，避免写入仓库、截图和日志。

```bash
.venv/bin/python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```

## 数据保留策略

组织管理员进入「系统设置 → 运行与备份 → 数据保留策略」。审计记录和未关联附件分别设置，默认永久保留。可选 30、90、180、365 天，或自定义 1 至 36500 天。保存满 24 小时后由后台调度首次检查，之后每天检查一次。缩短期限会影响已有数据，建议先备份并另存副本。

- 审计记录按事件时间计算，附件按上传时间计算。只清理超过期限、没有业务引用且校验通过的附件。任务、交付、会话、草稿、报告和导出仍在引用的材料继续保留。Excel 导入原件单独管理。
- 点击最新备份的附件数量可核对备份时的文件名、关联任务、文件大小和上传时间。一份附件关联多个任务仍只计一次。运行状态分别显示最新和全部登记应用备份的文件大小合计。
- 点击「手动清理」先预览数量和预计空间，确认后立即执行。除过期数据，还会在校验最新备份后清理可安全识别的旧应用备份。最新备份、外部副本、迁移和部署回退备份不在清理范围。范围变化时需要重新预览。
- 「清理历史」保留最近 100 条实际清理记录，包含手动、定期和备份替换。空间按附件和备份文件大小计算，删除审计记录后 SQLite 可复用页，不计入释放空间。启用前的清理不会补录。

## 升级和恢复

1. 用组织管理员账号打开「系统设置 → 运行与备份」。点击「创建在线备份」保存数据库、附件和 Excel 导入原件。新备份校验并登记成功后才清理旧应用备份。创建失败时仍可使用上一份。
2. 页面只列出最新一份。选「恢复」，核对时间和备份 ID，点击「校验并试恢复」。试恢复会检查数据库完整性、外键、文件清单和哈希，在隔离目录还原数据，返回成员、项目、任务、报告快照、附件和导入原件数量，随后清理副本。正式服务继续使用当前数据。[查看操作界面](screenshots.md#如何验证备份)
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

在本地演示服务运行且已安装 Chrome 的机器上，可以额外执行以下验收。它会在演示库内新建工单，使用两个演示账号进行派发、工时、送验、退回、重新送验和验收。请使用独立演示目录。

```bash
TASK_CENTER_TEST_URL=http://127.0.0.1:8000 .venv/bin/python tests/e2e/smoke.py
```

若页面提示未构建，先检查前端构建结果和 Node 版本。若空库启动失败，优先核对演示开关、初始化邮箱和密码长度。若看不到某项目或团队报告，先检查成员、项目和管理权限。更多规则见[贡献指南](../CONTRIBUTING.md)。
