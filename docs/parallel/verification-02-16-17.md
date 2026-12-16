# 身份交接、恢复和试用复核

2026-12-16。对照[设计 F02、F16、F17](../devflow-product-design.md)及[会话 00](session-00.md)。本记录区分合成数据验证、可交付代码和外部验收。历史试点记录仍对应当时的构建。

## F02 权限和离职交接

- [管理员界面](../../frontend/src/components/Offboarding.vue)在「团队与项目」内。模拟角色沿用现有项目和团队关系，展示可见项目、任务数量和草稿管理范围。普通停用网页登录依旧与完整离职分开。管理员不能办理本人离职。
- [离职服务](../../backend/src/task_center/offboarding.py)在原清单上补充待确认操作、OAuth 授权和 Codex 待授权或进行中的接力。交互设备未开启后台执行时也要复查。未结任务显示标题、角色、状态和已有交付版本。清单不返回会话指纹、授权码或邮箱。清单相同数量下的设备模式、接力状态或授权变化也会使原确认过期。
- 先核实外部进程和在途邮件，再移交主管和冻结中的工作，逐单选择具备资格的接替人。确认撤销后按项移交，保留原交付署名和已结束接力。提交回执前重新查登录、授权、设备、任务和成员关系。仍有遗留时返回待重试并保留已完成步骤。旧回执不会被标注成已经过新增复查。
- [交接步骤](offboarding.md)和[测试](../../backend/tests/test_offboarding.py)覆盖管理员边界、版本冲突、重复确认、失败后重试、个人及代发凭证、授权残留和交付历史。外部进程停机、客户端缓存清理和已发出邮件仍需人工复核。

## F16 自托管和隔离恢复

- [源码镜像](../../deploy/Dockerfile)、[预构建前端镜像](../../deploy/Dockerfile.prebuilt)、[镜像 Compose](../../deploy/compose.image.yaml)和[安装指南](../getting-started.md)已有交付路径。安装指南与脚本不能替代实际镜像交付。诊断显示本机缺少 Docker CLI，本轮没有构建、发布或拉取镜像。
- [运行与备份](../../frontend/src/components/BackupSettings.vue)查询迁移版本、空间和签名密钥文件状态，独立恢复点保留 1 至 30 份。管理员将整个恢复点与独立保管的清单摘要用于[离线导入](../../scripts/recovery.py)。配置与密钥分开保管。原线上轮换备份与恢复点各自管理。
- [恢复处理](../../backend/src/task_center/recovery.py)只写入独立新卷。先验清单和附件，核对任务、交付、附件和报告摘要。隔离范围新增 Codex 接力和交互设备，逐表检查会话、授权、规则、派单、租约、邮件和订阅，尚有活动项时终止生成新卷。试恢复界面可展开各类停用或清除数量。线上库与已结束接力记录不变。
- [恢复测试](../../backend/tests/test_recovery.py)覆盖旧卷升级、副本隔离检查失败、源卷不变、摘要不符、磁盘不足、清单及附件损坏等情形。上线前仍按[演练说明](recovery.md)人工复核签名信任、各端重新配对、外发计划及旧镜像旧卷回退。未做生产切换。

## F17 试用和支持

- [本地网站](index.html)提供[90 秒合成演示](devflow-demo.webm)、[分镜](demo-script.md)、[个人及管理入门和四周观察表](pilot.md)、[安装与排错](../agent-plugins.md)、[历史兼容记录](client-matrix.md)和隐私反馈说明。页面说明更新至插件 2.1.4。本轮支持接口回归时为 2.1.2，历史兼容记录保留原版本。尚未公开发布。
- [试用启动器](../../scripts/pilot.py)隔离环境变量，禁用 .env 与自动调度，使用新的合成库和操作系统分配的本机回环端口。以 Uvicorn 实际打印的地址为准。正常关闭或 Ctrl+C 只清理本轮目录。强制终止、断电后的遗留目录须人工核实，访客使用独立浏览器上下文。禁止接入外部业务服务。[启动器测试](../../backend/tests/test_pilot.py)替代子进程验证参数和目录生命周期，不启动服务。
- [插件连接页](../../frontend/src/components/Feature01.vue)提供中英帮助和反馈清单。帮助页保留同源返回入口。只读角色不展示插件安装和管理凭证入口。桌面外壳同源导航策略已核对，未操作实际 macOS 或 Windows 窗口。
- 具备读取权限且可发现扩展的客户端调用 `get_integration_capabilities`，返回本次授权工具、可用安装包版本、已知客户端和最近上报的数字版本、当前凭证对应设备的在线与暂停状态、限制及反馈链接。无上报时不猜测版本。个人签发且含管理范围的管理员凭证额外获得管理页面链接，仍须在浏览器登录复核，不开放离职、备份或恢复写工具。详见[入口](../../backend/src/task_center/feature01.py)、[双语帮助页](../../backend/src/task_center/plugin_support.py)与[接口测试](../../backend/tests/test_integration_contract.py)。帮助页无发送表单，不上传会话。
- 用户首单、四周观察、四类宿主真实撤权与重连、各操作系统安装及团队正式交付尚需相应人员、环境和授权。无观测结果的指标保持待验。

## 复验

先用新增测试复现交互设备漏计、接力未纳入清单、残留授权仍返回完成、恢复未复核、试用目录遗留及插件帮助缺失。修复后合成后端 86 项、前端 46 项通过。最后调整回环端口后又单独通过启动器两项。对 Feature01、Offboarding、BackupSettings 的独立严格类型检查通过。下列测试临时目录仅供本轮使用。

```bash
.venv/bin/python scripts/pilot.py --diagnose
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-03/ops" PYTHONPATH=backend/src \
  .venv/bin/python -m pytest -q --tb=short --basetemp="$PWD/.agent-tmp/design-review-03/pytest-ops" \
  backend/tests/test_{offboarding,recovery,pilot,organization_report_permissions,migrations,integration_contract}.py backend/tests/test_backup*.py
npm --prefix frontend test -- tests/backup-{operations,retention}.test.ts tests/organization-{members,workbench}.test.ts tests/feature01.test.ts
```

## F16 旧备份入口追加验证

对照[恢复弹窗](../../frontend/src/components/BackupRestoreDialog.vue)时发现，旧版轮换备份仍使用[离线恢复命令](../../scripts/restore.py)。原流程仅清理浏览器会话和邮箱验证码。修复前的合成回归在恢复副本中读到仍有效的插件凭证。

[轮换备份与试恢复](../../backend/src/task_center/integrations/operations.py)和[多恢复点](../../backend/src/task_center/recovery.py)现共用[隔离与复核逻辑](../../backend/src/task_center/restore_isolation.py)，均在生成可用目录前复核。迁移后再查一次，避免升级新增的计划或设备被默认启用。旧命令保留新目录或空目录限制，多恢复点命令仍需全新路径与带外摘要。旧命令不会给予旧备份额外的来源保证，管理员仍应先核对备份完整性和可信来源。

[新增回归](../../backend/tests/test_recovery.py)在临时目录实际执行旧命令，确认凭证停用、交互设备暂停、接力撤销、队列取消、订阅停用、原任务保留、备份哈希及模拟在线库不变。模拟隔离失效时，试恢复被拒绝，已有空目录保持为空。以下 71 项通过，其中包含备份、迁移及前述插件契约的交叉回归。未触碰真实卷、人员账号或外部消息。

```bash
PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$PWD/.agent-tmp/design-review-03/ops" PYTHONPATH=backend/src \
  .venv/bin/python -m pytest -q --tb=short --basetemp="$PWD/.agent-tmp/design-review-03/pytest-ops" \
  backend/tests/test_recovery.py backend/tests/test_backup*.py backend/tests/test_migrations.py \
  backend/tests/test_{office_plugin_contract,plugin_cross_host,integration_contract}.py
```

## 手机主屏幕帮助与备份操作复核

- [主屏幕帮助](../../frontend/src/components/MobileInstall.vue)位于移动侧栏导航末尾。按手机浏览器标识、触控及宽度不超过 735 CSS 像素判断。浏览器提供安装事件时使用原生入口，否则按平台提供可展开的可选步骤，无需输入链接。桌面、大屏、已识别的应用内浏览器及独立运行模式不显示。接收到安装信号后，同一标签页不再重复提示。普通网页无法确认其他浏览器或其他设备的安装状态。
- [备份设置](../../frontend/src/components/BackupSettings.vue)和[试恢复对话框](../../frontend/src/components/BackupRestoreDialog.vue)明确标识「隔离试恢复」。试恢复只验证隔离副本，不会切换在线数据。正式切换仍由管理员另行停服、核对和执行，操作权限和接口未改动。
- [专项测试](../../frontend/tests/mobile-install-backup.test.ts)使用模拟浏览器信号、内存渲染与中英文组件输出。下列范围含既有测试，共 35 项及源码类型检查通过。未安装到真实设备，未操作在线备份或切换数据。

```bash
cd frontend
npm test -- tests/{mobile-install-backup,backup-operations,backup-retention,admin-i18n,i18n}.test.ts
node_modules/.bin/vue-tsc --noEmit
```
