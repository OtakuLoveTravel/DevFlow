# DevFlow GitHub 首发清单

目标：让没见过 DevFlow 的开发人员，不用配置模型或安装插件，也能用一张示例工单理解「Agent 交付可以接手、可以复核、由人验收」。这是公开发布流程，不使用公司的数据库、账号、地址或凭证。

## 1. 公共试用放行

- 主分支更新和未填写版本标签的手动运行只做验证。发版任务失败时，可以指定已有的版本标签重试，不能覆盖已推送的版本镜像。确认 [Container release](../.github/workflows/container-release.yml) 把 Linux amd64 与 arm64 都跑绿。首次发版使用独立服务版本，例如 `v0.1.0`，不把 Codex 插件或桌面客户端版本当服务版本。
- 只有准备对外发布时才打并推送 SemVer 标签。等待构建、浏览器演练和 GHCR 出包。必要时将容器包可见性设为公开。
- 在没有登录 GHCR 的环境验证两个架构：

  ```bash
  bash tests/e2e/verify_public_image.sh ghcr.io/otakulovetravel/devflow:v0.1.0
  ```

  首版验证未通过时保留源码入口和「镜像待发布」，不要把缺失权限的 `:demo` 放首屏。验证通过后，将确切版本、运行命令、验证范围及升级说明放到 GitHub Release，再让主页首个入口指向它。源码入口保留。
- CI 合成任务演练必须能复核 v1 的退回、由人通过 v2、随后在团队周报中看到正确结论。不要用只有登录成功的健康检查代替首次体验验收。macOS 系统确认、跨电脑接力和无人值守不可凭这个演练宣称通过。

## 2. 第一次体验与真实项目

1. 点「直接体验示例验收」，直接打开示例任务。不要求模型密钥、个人账号、桌面 App 或 Codex 插件。
2. 在同一页面核对第一版为什么退回、第二版验证了什么。本人通过后打开示例团队周报。公开试用环境只监听本机，使用合成数据，并关闭定时发信和调度。
3. 有收获之后再接自己的仓库。网页「新建任务」可贴公开 GitHub Issue 并读取标题、正文和其中明确列出的验收条件；不覆盖你已填的字段。PR 可在送验时附带当前提交链接。私库可手动填信息并仅关联网页，DevFlow 不会索要 GitHub Token。关联 Issue 时会清除因只有一个可选客户而自动填入的值。手选客户、当前筛选、上次选择和已有草稿的客户都保留。内部草稿可以不选客户，普通任务仍需选择客户。它读取的是快照，不自动同步、不评论、不改 Issue 状态、不合并 PR，也不把 PR 已打开或已合并当作测试通过。

## 3. 发版之后再更新 GitHub 外观

向仓库 About 粘贴：

> Self-hosted handoffs and human review for coding agents. Go from a GitHub issue to evidence-backed delivery.

建议 Topics：`coding-agents`、`mcp`、`self-hosted`、`developer-tools`、`task-management`。

- Website 指向经匿名验证的公开试用或 Release，不指向公司内网地址。
- Social preview 上传 [现有分享图](assets/ui/devflow-social.png)。主页保留 [30 秒示例动图](assets/ui/handoff-preview.gif)。验收说明、截图和演示号都用合成材料。
- 发布帖先说「Agent 说做完了，谁来核对？」再展示第一版退回、第二版证据和验收。不要用功能目录或星数开头，不承诺自动合并、跨机器交接或生产无人值守。

## 4. 用首批试用结果决定下一次改动

测试目标，不是承诺：先请 5 位正在使用 Codex 或 Claude Code 的开发者，在不看说明以外材料的情况下试。记录从应用就绪到首次验收的时间、在哪一步卡住、7 天内是否主动建第二张任务。把「可独立完成首次验收」放在 Star 之前。

GitHub Traffic 看访问、克隆和来源；首次体验是否跑完靠主动问试用者或用户自愿提交的反馈，不给自托管默认加遥测。公开问题或截图勿包含真实工单、私库链接、密钥或客户材料。
