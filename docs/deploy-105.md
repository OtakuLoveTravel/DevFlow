# 单容器升级与回退

首次安装请先阅读[安装与维护](getting-started.md)。本文适用于一个 FastAPI 进程、一份 SQLite WAL 数据卷的部署。下文以仓库的 [Compose 配置](../deploy/compose.yaml)为例。使用预建镜像、绑定主机目录或自定义端口时，将对应的命令和地址替换为自己的部署配置。

## 升级前

1. 记录当前镜像的不可变 ID、版本、端口、运行用户、内存上限和挂载位置。保存原镜像，准备回退时使用。不要把含有环境变量的完整容器信息发到公共问题单。
2. 在「系统设置 → 运行与备份」创建[应用备份](getting-started.md#升级和恢复)，核对数据库、附件和导入原件的哈希。将备份复制到独立存储，另外保管配置、邮件主密钥、外部服务密钥和恢复步骤。
3. 使用新目录运行 [restore.py](../scripts/restore.py)。恢复时检查 SQLite 完整性、附件和导入原件。再对恢复库执行外键检查，并核对用户、项目、任务、交付、报告快照和订阅。需要保留历次备份、导出缓存等其他文件时，另做完整卷备份。
4. 在副本上演练迁移。隔离网络和凭证，避免副本调度真实邮件或客户端。确认空间足以存放原卷、备份和迁移时创建的数据库副本。

```bash
docker compose -f deploy/compose.yaml ps
docker compose -f deploy/compose.yaml images
docker compose -f deploy/compose.yaml build task-center
```

从源码构建使用 [Dockerfile](../deploy/Dockerfile)。使用[预构建模板](../deploy/Dockerfile.prebuilt)时，构建上下文应包含后端源码、数据库迁移、依赖锁、Alembic 和 Python 项目配置、前端构建目录 `frontend-dist/`、两份客户端技能目录、三个执行脚本和 `scripts/restore.py`。以模板中每一条 `COPY` 为准。不要打包本地配置、真实数据、凭证或开发日志。

## 将应用备份恢复到新目录

在「系统设置 → 运行与备份 → 恢复」核对最新备份时间，选「校验并试恢复」检查还原结果。页面不直接覆盖运行中的数据库。如果要恢复另存的旧版本，请指定那一份的完整目录。目录内应有 `manifest.json`、`database.sqlite3` 以及清单引用的文件。单独的 `pre-migration-*.sqlite3` 不包含全部文件。

以下命令在主机上使用带恢复脚本的匹配镜像。先按[备份与恢复步骤](getting-started.md#升级和恢复)将应用备份复制到主机，确认当前用户有读取权限。用实际镜像 ID 和备份目录替换示例值。只读挂载输入，将新的输出目录放在仓库和运行卷之外。

```bash
IMAGE_ID='替换为匹配备份的镜像ID'
BACKUP_DIR='/path/to/backup-id'
RECOVERY_ROOT="$(mktemp -d "$HOME/devflow-recovery.XXXXXXXX")"
docker run --rm --pull=never --network=none --read-only --user "$(id -u):$(id -g)" \
  --tmpfs /tmp:rw,mode=1777 --cap-drop=ALL --security-opt=no-new-privileges \
  --mount "type=bind,src=$BACKUP_DIR,dst=/backup,readonly" \
  --mount "type=bind,src=$RECOVERY_ROOT,dst=/restore" \
  "$IMAGE_ID" python scripts/restore.py /backup /restore/data
```

脚本只写入新目录或空目录。核验完成后再发布 `$RECOVERY_ROOT/data`，校验失败时不切换。恢复库清空历史浏览器会话、邮箱验证码和未随卷复制的旧备份记录，导出缓存按需重建。

正式恢复时停服并保留原数据卷、配置和密钥。先在断网环境中核对备份时点之后的新数据、停用登录的账号、独立授权、订阅及待发邮件，避免遗漏写入或重复投递。确认运行用户能读写恢复目录（默认容器 UID/GID 为 `10001:10001`），再将验证后的目录挂载到 `/data`，按下文启动和核查。需要回退时先保留新写入。

## 切换

安排短暂的维护窗口，暂停所有写入。停止本服务后保留最后一份完整卷和当时的配置。若使用 SQLite 在线备份接口，核验最终数据库快照已包含 WAL 中的已提交内容。不要仅复制运行中的主数据库文件。

```bash
docker compose -f deploy/compose.yaml stop task-center
# 在这里完成并核验最后的停写备份
docker compose -f deploy/compose.yaml up -d --no-build --no-deps task-center
docker compose -f deploy/compose.yaml ps
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

启动会按 Alembic 顺序升级。已有数据库跨版本时，服务还会在数据卷的 `backups/` 下生成迁移前数据库副本。该副本不含附件和配置。

| 迁移 | 升级后重点核对 |
| --- | --- |
| `0019` | 存量报告、订阅的周期为周报，原投递计划和开关保留 |
| `0020` | 新增任务来源关联，原任务、依赖和附件关系保留 |
| `0021` | 新增本人订阅、月发送日和独立月份记录。历史代设订阅保留原范围 |
| `0022` | 新增可空的 `projects.created_at`。已有项目时间留空，新项目按实际创建时间记录。升级前后的项目总数、原有字段和授权关系应一致 |
| `0023` | 为日报、周报、月报建立历史索引。每份快照应对应一条 `report_snapshot_refs` 记录，原有报告正文、版本和投递记录保持不变 |
| `0026` | 交付增加可选审校记录。历史交付原字段不变 |
| `0027` 至 `0029` | 增加确认请求、设备、派单和远程授权。核对原有订阅、智能体凭证、工作区映射及租约，确认 v1 清单、个人资料和 MCP 入口可用。检查新版插件清单和签名，见[插件验证](plugin-e2e.md) |

首次建立索引时需要读取全部历史快照，重启前请在独立副本演练，预留构建时间和磁盘空间。可在副本上执行以下只读查询，两项缺失计数都应为 0。

```sql
SELECT count(*) AS missing_refs
FROM report_snapshots AS s
LEFT JOIN report_snapshot_refs AS r ON r.snapshot_id = s.id
WHERE r.snapshot_id IS NULL;

SELECT count(*) AS orphan_refs
FROM report_snapshot_refs AS r
LEFT JOIN report_snapshots AS s ON s.id = r.snapshot_id
WHERE s.id IS NULL;
```

升级时还要核对已停用登录的成员。登录开关仅限制网页登录，已经授予的项目关系、独立 MCP 凭据、发件账号和订阅继续按各自规则生效。如需撤回权限，请按[账号交接清单](organization-and-login.md#停用登录后会发生什么)分别处理。

## 上线核查

如果升级包含虚拟办公室，先按[部署模板](../deploy/.env.example)核对可选城市配置。打开 `/office`，检查工位加载、时钟走针和成员队列。在「查找与记录」核对配置城市。未配置天气服务时无需等待网络响应，内网部署见[离线设置](office-floor.md#部署城市与天气)。

- 两个健康接口返回 `UP`，就绪检查能访问数据库。检查容器健康、重启次数、内存和日志中的错误。内存受限时使用 `task_center.production:app` 入口限制高开销报告计算的并发。
- 对比停写前后的表行数和旧字段内容，单独核对新增字段、外键、附件与导入原件。服务恢复写入后，正常访问可能新增会话、审计或调度记录。
- 查看工作总览、任务和报告，核对历史快照及已暂停任务。访问 `/agent-subscription`，按[客户端指南](agent-subscription.md)校验下载包。使用隔离账号和模拟发送验证任务通知及邮件订阅。
- 将版本、备份目录、核验结果和回退入口保存在运维侧。公共文档和截图只使用演示数据。

## 回退

停止新服务并保存异常现场。确认切换后有无新增业务写入，有写入时先核对差异，避免还原旧卷丢失新工作。将升级前的完整备份恢复到新目录，核对权限和哈希，使用匹配的旧镜像和配置启动，重新执行健康、业务和文件核查。不要让新旧实例同时写同一数据目录。已有日报、月报、自助订阅或关联任务时，旧版本无法正确解释这些记录，应使用配套恢复点。
