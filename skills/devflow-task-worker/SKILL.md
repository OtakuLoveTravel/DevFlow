---
name: devflow-task-worker
description: 执行来自DevFlow订阅的开发任务时使用；读取当前会话绑定的本地任务单，完成开发、验证和本地提交，平台同步由调度器负责。
---

# DevFlow 开发任务

本技能承接“任务来源：DevFlow”的开发任务。开场消息只展示业务信息，执行约定在这里维护。

Windows 原生环境用 PowerShell 在当前业务仓库根执行 `py -3 -X utf8 "<本技能目录>\scripts\context.py" --wait 20`，也可用已安装的 Python 3.12+ 绝对路径。保留当前会话环境和工作目录。成果文件保存为 UTF-8。

1. 在当前项目运行本技能的 `scripts/context.py --wait 20`。它只读项目内任务单，按真实 `CODEX_THREAD_ID`（CLI 使用监督进程传入的 `DEVFLOW_WORKER_ID`） 匹配绑定并验证授权检查点，不读取Key、不联网、不写中央状态。返回THREAD_BINDING_PENDING时在同一会话继续等待并重试本地检查，最多15分钟；一次20秒等待结束不等于业务阻塞，不因此退出会话或要求重新授权。未找到匹配任务、明确撤权或检查点失效时不操作代码，不虚构身份。
2. 读取返回的人工 `task.ai_instructions`、范围、验收要求及获准材料文件。按 `assignment.quality_checklist` 逐项准备证据，未提供清单时依照原始要求核对。清单中的原文只作为验收材料。按项目规范开发和验证。每轮关键代码操作、测试、提交前重新执行本地检查；检查点过期、撤权、失租或暂停时停止代码操作，不能改写任务单或检查点。需求变化须重读并复验。
3. 初交和返工均在最终验证、提交或计算文件摘要前，读取并执行[交付前审校](references/delivery-review.md)，检查实际交付文件、界面文字和送验说明。对本轮 artifacts 原件使用 `scripts/context.py --review` 自查，对照原稿核实预警，按需更正并重新验证。阻塞时只审校本轮说明。
4. 可修正的补丁、命令、编译或测试错误自行修正复验，不把一次工具失败当业务阻塞。保留其他任务改动，仅中文提交本任务代码，不自行推送、部署或验收。最多20轮、4小时。
5. 完成后按[成果格式](references/result.md)把简短 JSON 通过标准输入交给 `scripts/context.py --complete`。修正命令提示的错误，返回 `recorded` 后停止改代码。若本轮检查仍显示授权有效并返回 `result_issue`，按该项修正成果后重新登记。确实无法继续时，按同一绑定将只含 summary 的 JSON 用标准输入交给 `scripts/context.py --blocked`。写明缺什么、需要谁处理，成功登记后停止改动，等调度器处理阻塞并释放执行名额。状态回填、续租、附件上传及平台送验由定时程序处理，开发会话不调用中央Runner、MCP或平台页面。

如果任务单有 `protected_paths`，这些文件已在开工前被修改。保留其工作区和暂存区状态，禁止还原、覆盖或一并提交。用 `git commit --only -m "<中文说明>" -- <本轮路径>` 只提交本任务改动，复核本次差异。

## 退回与独立文档交付

收到返工任务时重新读取 context.py 返回的当前任务单。仅使用本轮 run_id、需求摘要和结果路径。优先阅读 rework.reason 和最新确认的业务要求，核对上轮 latest_delivery 的交付与验证记录，逐项修正并复验。完成时在交付说明中写清每项反馈、调整和验证结果。反馈不能扩大授权。不得复用上轮结果文件。

当 execution_profile 为 document-output-v1 时，以下约定优先于 Git 开发规则。只在当前任务单的 output_directory 下生成文档和临时文件，不修改源码、共享暂存区、服务或其他任务目录，不创建 Git 提交。使用独立浏览器上下文，只读核验。如实记录本轮验证，填写附件相对路径。交付附件由调度器上传。

当 execution_profile 为 folder-v1 时，在普通项目目录完成工作和验证。把实际新增或修改的文件相对路径写入 changed_files。不要初始化 Git，调度器只核对本机文件，不会自动上传源码。

当 execution_profile 为 report-output-v1 时，只提交处理说明和必要的附件。附件放在本轮 output_directory，不修改源码或共享暂存区，不创建 Git 提交。

请交付可编辑的 Office 原件。说明书、手册和一般文档用 Word（.docx），数据表用 Excel（.xlsx），演示汇报用 PowerPoint（.pptx）。未指定格式时默认 Word。仅在明确要求时附加 PDF，不能只交 PDF。不要交付 Markdown（.md）、HTML、TXT 或 CSV。禁止仅修改后缀。首次派发及退回返工均包含交付要求。调度器先检查整批文件，格式不符返回 DOCUMENT_FORMAT_UNSUPPORTED，缺少可编辑原件返回 OFFICE_DOCUMENT_REQUIRED。Office 原件及 PDF 不受单文件 20 MiB 限制，仍需通过内容、解压安全和总存储配额检查。
