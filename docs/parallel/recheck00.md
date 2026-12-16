# F02、F16、F17 复核

- [离职交接](offboarding.md)补充开发活动来源计数与停用，仅停用离职成员持有的来源，不改变其他人绑定和历史活动。
- [隔离恢复](recovery.md)在原本已清除 Web 登录与邮箱验证的基础上，清除未消费的任务确认链接。保留原在线库与已处理历史。
- [本地网站](index.html)提供演示片、个人及管理员入门、客户端矩阵、帮助与反馈等入口。可在仓库内直接打开，尚未公开发布。新[试用启动器](../../scripts/pilot.py)每次生成独立目录，关闭自动调度，只监听本机。诊断参数不启动服务、不读取用户业务数据。见[试用说明](pilot.md)。
- 后端下列 40 项通过，验证了模拟启动的环境隔离和重置、合成成员交接与副本恢复。诊断实测发现本机没有 Docker CLI，未构建和发布镜像。网站本地链接存在性已检查，尚未真实招募、发送反馈或开展四周试点，也未实测 Windows 启动。

```bash
.venv/bin/python scripts/pilot.py --diagnose
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/office-dev/00/opscheck" PYTHONPATH=backend/src .venv/bin/python -m pytest backend/tests/test_{offboarding,recovery,backup_retention,pilot}.py -q --tb=short
```
