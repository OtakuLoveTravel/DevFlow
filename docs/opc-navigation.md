# 双模式入口与标签页切换

2026-12-30　P0-05 的操作记录来自临时构建和合成账号。共享实例未启用试点。本文覆盖入口、客户登记和归档，目标、岗位与 AI 派发留在后续阶段。

## 开放和退出试点

1. 仅在获准的隔离实例完成[空间迁移](opc-spaces.md)，把 `TASK_CENTER_OPC_ENABLED` 设为 `1` 并重启该测试服务。默认不配，原首页和原任务地址保持团队模式。
2. 管理员打开「系统设置 → 我的账号 → 一人公司试点」，核对本人或指定成员，点击「开放入口」。成员资格有版本校验。操作冲突时先重读当前结果。
3. 获准成员从右上角「一人公司」进入 `/opc`。窄屏显示楼宇图标。新装且尚无项目的管理员也可从创建首个项目的页面直接进入。输入名称、确认时区，点击「创建并进入」。沿用当前账号。
4. 在「客户资料」中添加客户。另一标签页仍可查看原团队任务。个人页在设备被占用时只显示占用提示，不展示任务、账号凭证或租约编号。
5. 通过「返回团队」回到 `/`。需要保留历史并停止新增时，经营者可先核查在途工作，再点「归档空间 → 确认归档」。归档后保留只读资料，不能再建同一个人的第二个空间。
6. 管理员可按成员「关闭入口」。全部停止时关闭实例开关并按原发布流程重启。页面在返回焦点、收到同浏览器变更信号或下次请求时复核权限。服务器每次核对写入资格。已打开但未触发复核的画面不具备远程擦除能力。

## 防止旧数据回填

[页面切换](../frontend/src/workspaceBoundary.ts)使用完整页面导航，各页按自己的地址恢复。没有跨页共用的“当前空间”。切换或退出后旧请求失效，文件下载在内容返回后再次核对。新页面不继承筛选、已选任务、草稿表单和附件上下文。团队成员主动保存在当前会话中的便笺密文由原团队页面管理，个人页不读取或删除它。主动退出仍沿用已有清理规则。

跨标签页只发账号、资格或个人资料已变化的信号。接收方重新请求本人数据。客户端携带当前账号标识用于发现会话变更，服务器以登录会话鉴权，不用该标识授予访问权。账号不一致时拒绝请求。归属异常时只显示核查提示，不加载其他团队。

## 已执行的浏览器场景

| 场景 | 实际操作与结果 |
| --- | --- |
| 空项目 | 未开放时访问个人地址回到创建首个项目页。管理员开放本人入口，创建个人空间再返回，原创建团队项目操作仍在。关闭实例开关后入口消失 |
| 1366 × 850 与 390 × 844 | 在中文和英文间切换，分别检查创建向导、客户行、设备提示与管理按钮。标题、表单及卡片没有横向溢出。窄屏可操作双重归档确认 |
| 两个标签页 | 一页打开已领取的团队任务，另一页从团队首页进入个人空间并新增客户。两页进入同一个人空间，在一页归档，另一页未提交的客户输入框随即消失。再次打开团队原链接仍可见原任务 |
| 延迟及换号 | 用 Chrome 的桌面端标识布局挂起归档前的查询，等待另一页归档生效，再放回旧响应，仍为只读。切换登录账号后复核回到团队页。没有验证原生桌面应用的安装和窗口行为 |
| 键盘与错误恢复 | 从团队登录页按回车登录。首次查询断网后用回车重试、Tab 依次聚焦时区和确认按钮，创建空间并登记一条客户资料。模拟专用团队负责人异常，页面隐藏客户资料，修复测试映射后重试恢复原资料。建空间请求仅一次 |
| 团队副作用 | 除语言偏好外，浏览器仅产生建空间、客户和归档三次写入。任务、租约、任务事件、通知队列和执行请求五张表逐行一致 |

## 如何重跑

本机需要已安装的前端依赖、Python 测试环境、Playwright 和 Chrome。命令从仓库根目录执行，网页请求由测试客户端拦截，不会连接真实业务实例。

```bash
mkdir -p .agent-tmp/opc-regression
RUN_DIR=$(mktemp -d "$PWD/.agent-tmp/opc-regression/browser.XXXXXX")
mkdir -p "$RUN_DIR/shots"
cd frontend
./node_modules/.bin/vue-tsc --noEmit
./node_modules/.bin/vitest run --maxWorkers=1 --no-file-parallelism \
  tests/opc-workspace.test.ts tests/opc-navigation.test.ts tests/viewer-navigation.test.ts tests/compact-layout.test.ts
./node_modules/.bin/vite build --outDir "$RUN_DIR/dist"
cd ../backend
PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 PYTHONPATH="$PWD/.." \
TASK_CENTER_DATA_DIR="$RUN_DIR/data" TASK_CENTER_DATABASE_URL="sqlite:///$RUN_DIR/unused.sqlite" \
TASK_CENTER_DISABLE_SCHEDULER=1 DEVFLOW_OPC_BROWSER=1 DEVFLOW_OPC_DIST="$RUN_DIR/dist" \
DEVFLOW_OPC_SHOTS="$RUN_DIR/shots" ../.venv/bin/python -m pytest -q -p no:cacheprovider \
  --basetemp="$RUN_DIR/pytest" tests/test_opc_entry.py tests/test_opc_browser.py
```

[页面测试](../backend/tests/test_opc_browser.py)保存合成样本截图。另见[迟到请求与下载](../frontend/tests/opc-workspace.test.ts)、[真实租约复核](../backend/tests/test_opc_entry.py)和[团队查询对照](opc-query-verification.md)。
