# 一人公司空间与团队兼容

2026-12-30　P0-02 至 P0-05 已在隔离环境实现创建、查询、客户登记和归档。[网页入口](opc-navigation.md)使用同一套会话。阶段放行前，共享实例保持关闭。

## 创建与归档

实例开关 `TASK_CENTER_OPC_ENABLED` 只有值为 `1` 才开放。未配置时关闭。管理员还需按成员单独开放试点资格。两项都满足后，在职且可执行任务的本人可用网页登录会话创建一个空间。没有第二个账号，也不要求配置设备。

下列路径统一使用 `/api/v1/opc` 前缀。写操作沿用登录会话与 CSRF 校验。过期版本返回 `409`，应先读最新状态。管理员能维护试点资格，读取业务空间仍按本人身份判定。

| 方法与路径 | 输入和结果 |
| --- | --- |
| `GET /pilots/{user_id}` | 管理员读取成员资格、版本和实例开关。未配置成员的初始版本为 0 |
| `PUT /pilots/{user_id}` | 管理员提交 `enabled`、`expected_version`。变更保留操作者和时间 |
| `GET /space` | 本人读取 `enabled` 和 `space`。获准时附带 `owner_id`、设备是否占用 `device_busy` 及本人客户列表 `customers`。关闭后只返回 `enabled=false` 和 `space=null` |
| `POST /spaces` | 本人提交 `name`、`timezone` 和唯一 `request_id`。名称最长 80 个字符，时区示例为 `Asia/Shanghai` |
| `POST /spaces/{id}/customers` | 本人提交 `name` 和唯一 `request_id`，按空间保存客户显示名。归档后拒绝新增 |
| `POST /spaces/{id}/archive` | 本人提交 `expected_version` 和唯一 `request_id`。有进行中任务或有效租约时先核实停止情况 |

新建只接受名称、时区和请求号。服务端根据身份生成专用项目、团队和成员关系。写入失败会整笔回滚。相同请求重复提交返回原结果，相同请求号变更参数返回冲突。并发建同一空间也只保留一套记录。关闭试点后，即使重放历史请求也要重新核对资格。归档保留原项目、团队、客户和历史，不重新分配原标识。

## 数据约束

[0047 迁移](../backend/migrations/versions/0047_opc_spaces.py)从 `0046` 升级。新增四张表。存量项目及其任务不自动改归属。

[0048 迁移](../backend/migrations/versions/0048_file_scope_index.py)在 `task_files` 上补充按文件编号查找任务的索引。不会改变关联、共享标志或原有唯一约束。参考[查询复验](opc-query-verification.md)。

[0049 迁移](../backend/migrations/versions/0049_opc_delivery_scope.py)给使用个人项目、团队或客户标识的任务建立 SQLite 局部索引。只由历史交付版本引用的产出也受隔离保护。撤回两个索引不会改写原任务及文件。

| 表 | 约束和用途 |
| --- | --- |
| `opc_pilots` | 每账号一份试点资格，变更须核对版本 |
| `opc_spaces` | 所有人、项目、团队分别唯一。项目和团队标识必须与所在空间匹配 |
| `opc_customers` | 客户显示名归属具体空间。全局客户表只保存专用外键和技术名称，允许与团队及其他空间重名 |
| `opc_receipts` | 请求按操作人、动作和请求号去重，记录参数摘要与结果标识 |

项目、团队和客户分别使用 `opc:p:`、`opc:t:`、`opc:c:` 前缀。若已有相同前缀，迁移会在建表前中止。不要自动重命名历史业务数据。映射缺失或多出意外成员时，空间服务返回 `OPC_MAPPING_INVALID`。排查时先核实专用项目、主责团队、项目团队关系和两份成员记录。禁止将异常空间改挂普通团队。

## 复验与回退

从仓库根目录按[团队基线](opc-team-baseline.md)的步骤创建临时目录并进入 `backend`，将 pytest 文件列表换为以下三项。全程使用测试用户和临时 SQLite 数据库。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 \
TASK_CENTER_DATA_DIR="$RUN_DIR/data" TASK_CENTER_DATABASE_URL="sqlite:///$RUN_DIR/unused.sqlite" \
TASK_CENTER_DISABLE_SCHEDULER=1 ../.venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp="$RUN_DIR/pytest" tests/test_opc_spaces.py tests/test_migrations.py tests/test_opc_team_baseline.py
```

[空间测试](../backend/tests/test_opc_spaces.py)从空库和合成旧库验证升级。旧库备份后，在副本升级并逐行比较用户、项目、成员关系、客户、任务、负责人、前置、交付、评审及凭据等 13 张表。模拟事务中断时不能留下半套映射。恢复使用第三份副本，对照原始数据和版本并检查外键与完整性。

遇到异常先停用试点，保留专用标识。仅空表允许在线降回 `0046`。已写入试点或空间数据时，迁移阻止直接降级。需要整库恢复时，应先隔离新写入，保留差异和附件，在维护窗口恢复核验过的升级前备份并对账。不要将含个人数据的新库直接交给不识别空间的旧程序。
