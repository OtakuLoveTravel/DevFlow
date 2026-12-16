# 会话 02 接口

- 主控挂载 task_center.feature02.router 和 /feature-02 对应 Feature02.vue。全局快捷键由 index.html 导入的独立模块处理，Alt+N 打开 /feature-02?quick=1。登录和确认保留 /automation?intent=...。
- 会话 01 通过 load_extensions 加载 MCP。读取本人计划使用 workbench:read，保存速记另需 tasks:create，禁止代发凭证。工具只保存个人记录，不领取执行租约。团队创建复用 create_task / draft_tasks。
- 只读成员沿用 get_principal 限制，通过原 /tasks 维护本人创建的任务。个人写入不放宽公共白名单。
