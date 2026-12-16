# Codex 原生插件双会话接力验收记录

2026-12-16，在本机独立示例库 18739 实测 DevFlow 2.0.4。任务 TC-CA31C292FF，项目「研发效能平台」。本次与此前 18738 的演练分开。安装配对参考[接入说明](../agent-plugins.md)。

## 复核路径

1. 执行 `codex plugin list --marketplace devflow-local --json`，核对 devflow 版本和启用状态。配对后新开 Codex 对话，避免旧对话继续使用配对前的工具列表。
2. 在陈晨的项目授权范围内创建草稿，网页确认发布及对话领取。使用干净的本地 Git 副本，基线为 3a79318。演练仅执行已有测试，不向远程仓库写入。
3. 查看任务详情中的交付 v1，再到虚拟办公室按任务号过滤，回看会话上报、交接和验收。办公室约每 5 秒刷新一次，仅展示公开上报信息。

| 本地时间 | 观察结果 |
| --- | --- |
| 13:09:54 | 网页确认 start_here，会话 A 领取 |
| 13:10:46–13:11:00 | A 停止 verify-baseline，13:10:54 保存交接，13:11:00 确认停机，随后通过 Codex 原生能力创建 B |
| 13:12:12 | B 核对项目、提交和工作区后提交 resume_here，网页确认后换发执行租约 |
| 13:12:43–13:12:47 | B 上报 verify-regression，办公室显示运行中，陈晨有两项执行中、两项排队 |
| 13:13:05–13:13:14 | B 回归成功，自检后提交 v1，办公室显示陈晨递送给组织管理员 |
| 13:14:06 | 在示例主管账号下验收通过 |

网页确认和验收由演练操作者完成，确认后分别通知原生会话继续。未授权后台派单。新版本为成功的 resume_here 单独记录接力领取事件，旧任务保留原始历史，不补写。回放只使用当时的角色快照，不公开交接材料或租约。

复核测试在干净副本中执行，使用已安装项目依赖的 Python 环境。

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend/src python -m pytest -p no:cacheprovider -q \
  backend/tests/test_mcp.py::test_claim_progress_work_and_submit_round_trip \
  backend/tests/test_mcp.py::test_concurrent_claim_only_one_succeeds
```

B 与独立复核均通过两项。其他宿主、跨机器推送和无人值守派单不在本次实测范围。

## 重新启动示例库

本地服务未设为开机启动。在仓库根目录保留原有数据目录和配对配置，端口空闲时执行以下命令。清理该目录会丢失演练记录和配对状态。

```sh
PYTHONPATH=backend/src PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/native-codex/data" TASK_CENTER_PUBLIC_URL=http://127.0.0.1:18739 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DISABLE_SCHEDULER=1 .venv/bin/python -m uvicorn task_center.main:app --host 127.0.0.1 --port 18739 --no-access-log
```
