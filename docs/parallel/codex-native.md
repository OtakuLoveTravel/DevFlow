# Codex 原生插件双会话接力验收记录

## 2.1.0 单次授权演练与 2.1.4 复核

2026-12-16，北京时间。本机 18739 示例库，陈晨的「研发效能平台」项目，任务 **TC-1F576E5D21**。在桌面版选择「自动接力 → 步骤回放」，或在该服务的虚拟办公室打开这个任务。任务在本地 Git 副本上执行现成回归，基线为 `3a79318`，没有代码提交或远程推送。

| 时间 | 确认的记录 |
| --- | --- |
| 13:36:28 | 演练操作者在确认页同意这张任务的 30 分钟授权，允许交接一次。后台设备调度保持关闭 |
| 13:36:41～13:37:01 | 原生 Codex 会话 A 自动领取，执行领取、更新、送验往返测试，1 项通过，随后上报停止 |
| 13:37:21～13:37:33 | 第一次交接材料校验未通过，会话按要求纠正后保存。确认停止后只发起一次新会话，没有人工转贴或二次点击 |
| 13:38:19～13:38:40 | 原生 Codex 会话 B 接手，校验基线，验证并发只允许一人领取、领取到期和撤权立即生效，2 项通过。办公室当时显示在做和排队 2 项 |
| 13:38:59 | B 复核结果并提交交付 v1。送验后本次执行结束，独立重跑上述 3 项通过 |
| 14:07:19 | 演练操作者以示例主管角色核对并通过第 1 版交付。验收是独立动作，没有授予程序自验权限 |

本次测试了同账号、同项目、相同基线的两个真实会话。没有测试跨电脑代码传输，也没有启用任意任务的长期后台派发。执行期间的授权和下一会话的保留条件见[单任务接力实现](../../backend/src/task_center/codex_relay.py)。

**更新后复核**　送验后继续查询原执行上下文可能遇到范围结束，后续版本补充了工作台的接力回执。升级至 2.1.4 后，`codex plugin list --marketplace devflow-local --json` 显示已安装和启用，`get_integration_capabilities` 返回服务端和上次连接版本均为 2.1.4，状态在线。通过 `get_workbench` 限定任务号复核交接 1 次、会话 2 次、最新交付 v1。接力记录为 `submitted`，业务任务为 `accepted`。在 macOS 1.1.3 打开同一记录，可见 14 步、两个会话和一次交付。此项为回读，未用新版本另行派单。

## 2.0.4 逐步确认演练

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
TASK_CENTER_DESKTOP_RELEASES="$PWD/desktop/windows/dist" PYTHONPATH=backend/src PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/native-codex/data" TASK_CENTER_PUBLIC_URL=http://127.0.0.1:18739 TASK_CENTER_SEED_DEMO=1 TASK_CENTER_DISABLE_SCHEDULER=1 .venv/bin/python -m uvicorn task_center.main:app --host 127.0.0.1 --port 18739 --no-access-log
```
