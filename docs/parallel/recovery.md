# F16 自托管交付与恢复验收记录

关联[任务书](session-00.md)与[安装、导出和隔离恢复步骤](../getting-started.md#升级和恢复)。

## 已实现

恢复副本清除未使用的任务确认链接，保留已处理记录。原在线库不受影响。

- 组织管理员使用「运行与备份 → 恢复点与升级自检」。原在线备份仍轮换一份，独立恢复点每次创建确认保留 1～30 份。注册记录复用现有设置表，动作进入审计，不新增数据库表。
- `GET /api/v1/operations/recovery` 检查迁移头、容量和签名密钥文件属性。相同路径 POST 创建恢复点，POST 到 `/{id}/preview` 校验并试恢复。仅真人管理员可调用，写请求要求 CSRF。Codex、Claude Desktop、CodeBuddy 和 Cursor 的 MCP、订阅及执行器均不暴露运维工具。
- 创建时与传统备份共用文件锁，保留已验证的副本后再轮换。清单改变、路径异常、含额外文件时留存待人工检查。失败后如有未登记文件夹，核查审计、清单和磁盘后人工处理。
- 业务全量导出物为 `recovery/<编号>/`。独立复制到私有存储，带外保管清单摘要。用 [离线命令](../../scripts/recovery.py)导入新卷，可选执行迁移。恢复后清理旧会话，停用邮件、凭证和计划，核验任务、交付、附件和报告数量与逐行摘要。私钥、外部环境和存储配置另行托管。
- [本地源码镜像](../../deploy/Dockerfile)和[已构建前端镜像](../../deploy/Dockerfile.prebuilt)均包含恢复脚本。[离线 Compose](../../deploy/compose.image.yaml)仅允许加载本地镜像，默认回环地址。

## 验证范围

2026-12-16 在合成库及临时目录执行，未访问生产数据或密钥。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/recovery/data" PYTHONPATH=backend/src \
  .venv/bin/python -m pytest backend/tests/test_recovery.py backend/tests/test_backup*.py backend/tests/test_migrations.py -q
npm --prefix frontend test -- tests/backup-operations.test.ts tests/backup-retention.test.ts
(cd frontend && node_modules/.bin/vue-tsc --noEmit)
```

后端 34 项通过，其中新增 8 项。已覆盖空库与 0029 旧卷、损坏附件、签名文件缺失、容量不足、误删保护、并发锁、身份与 CSRF、审计、清单篡改、离线命令和副本隔离。前端既有 23 项通过，类型检查通过。独立解析离线 Compose YAML 成功。

## 尚需实机验证

本机无 Docker 命令，未构建镜像，未做容器或 Windows 实机演练。密钥检查不验证签名指纹。多恢复点不能代替异地备份。正式恢复须在隔离环境复核离职、权限变更、外部绑定、签名指纹与未完成工作。未切换任何在线卷，未重新授权真实客户端。
