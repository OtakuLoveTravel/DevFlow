# CodeBuddy IDE 工作台侧栏

2026-12-16 · 可选 VSIX 扩展。与 CodeBuddy Code CLI 的插件市场包分开安装。支持安装 VSIX 且兼容 VS Code 1.100 API 的 IDE 可试用，最终以使用环境、组织策略和实机效果为准。[官方兼容说明](https://www.codebuddy.cn/docs/ide/Support/Troubleshooting) · [Webview 安全约束](https://code.visualstudio.com/api/extension-guides/webview)

## 首次安装

1. 在「插件与订阅 → 插件与设备」选择 CodeBuddy IDE，运行[插件安装器](agent-plugins.md)，在浏览器核对设备码，以本人身份授予工作台权限。无需仓库目录或自动执行权限。
2. 保持相同平台和本机用户，下载该安装页的可选侧栏包，核对版本、签名和下载摘要。详细步骤见[插件签名](plugin-signing.md)。VSIX 文件与 IDE 插件包有各自的摘要。
3. 在 IDE 扩展管理中选择「从 VSIX 安装」，选择已核验的文件，按宿主要求确认。扩展 ID 为 `devflow.workbench`，安装后从活动栏打开 DevFlow。若组织禁用第三方扩展、工作区未受信任或版本不兼容，继续使用对话工具及同源 Web 工作台，不要取消宿主安全限制。
4. 切换项目和视图，检查列表是否与 Web 一致。任务列表每页 5 条，可前后翻页。新建任务和定向执行取决于本人的实际授权。需要本人确认的写操作在平台确认页完成。更换账号、更新权限或平台恢复后，点击侧栏顶部的刷新按钮重新读取可用工具。

已发布任务卡片的“虚拟办公室”通过同源 /office?task=任务ID 定位工位。浏览器按当前账号核对权限，打开页面不授予团队管理能力。

## 数据边界

扩展运行在本机 UI 宿主，使用与 IDE 桥接相同的本机凭证读取逻辑。只向随包固定的平台来源发送 MCP 请求和附件，不跟随重定向。页面无法取得密钥或按路径读取本机和工作区文件，不能调用任意命令。普通连接开放工作台查询、任务表单、项目、事件、草稿、本人确认意图、设备列表和定向执行请求与取消。页面不能直接领取、验收、授予 AI 自主执行权限或启动调度。

本人勾选交互处理权限，并在平台确认「在此对话处理」后，可在侧栏查看任务详情、回报进度、续期、释放任务和送验。选中的附件通过本地桥分块上传，不会授予工作区访问权限。每个侧栏同时处理一份文件，每块最多 96 KiB，单文件最多 100 MiB，平台另行检查格式和配额。未完成的内容只在内存暂存，空闲 180 秒清除，刷新侧栏或退出后需重新选择。上传完成后还需送验。

从扩展管理卸载侧栏只移除入口。若要同时断开 IDE，请在平台断开对应设备并停用本机 MCP 配置。更新侧栏需安装新版本的已核验 VSIX，回退时重新安装留存的可信版本。

单独核对下载包时使用来自可信仓库的 `plugins/verify.cjs`。下列命令在仓库根目录运行。替换为真实平台、独立核对的指纹和目标版本。

```bash
base='https://tasks.example.org'
fingerprint='替换为管理员确认的公钥指纹'
version='2.0.0'
dest='.agent-tmp/verify-sidecar'
mkdir -p "$dest"
url="$base/agent-subscription/plugins/codebuddy-ide/workbench.vsix"
curl -fsS "$url" -o "$dest/workbench.vsix"
curl -fsS "$url.signature.json" -o "$dest/signature.json"
node plugins/verify.cjs "$dest/workbench.vsix" "$dest/signature.json" "$fingerprint" "$base" "$version"
```

## 验证

使用 Node.js 与安装了开发依赖的后端环境，在仓库根目录运行以下命令。

```bash
.venv/bin/python -m pytest -q backend/tests/test_codebuddy_sidecar.py
```

测试覆盖 VSIX 签名及摘要、本机授权读取、可用工具交集、命令与跨域拦截，以及凭证失效后的页面降级。模拟宿主不代表真实账号联调。实机验收还应记录 IDE 版本、扩展版本、可见项目、建单返回编号及浏览器确认结果。
