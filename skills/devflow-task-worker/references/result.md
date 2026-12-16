# 本地成果格式

先按[交付前审校](delivery-review.md)核对本轮交付物和说明。只对最终验证过的版本记录证据与摘要。初交和返工的 completed 结果请填写 `delivery_review`，用 1 至 500 字说清本轮实际审校的内容、调整和未核实项。未执行时说明原因，不得虚构通过或复用上轮记录。

在context.py返回的result_path写JSON，先写同目录临时文件再原子替换。run_id、requirements_sha256复制当前任务单，thread_id使用真实CODEX_THREAD_ID，CLI 使用监督进程传入的 DEVFLOW_WORKER_ID。

完成结果：status为completed；填写真实commit_sha、summary、test_evidence、verification_rounds（至少两轮，含command、exit_code为0、result及真实时间）、artifact_paths（本项目内待上传文件相对路径，无附件为空数组）和links。不得虚构验证或提交。调度器会复核当前HEAD、干净工作区、需求、授权及租约后上传并送验。

真实业务阻塞：status为blocked，填写相同身份字段和具体summary。不把可修正工具错误当业务阻塞。

有 rework 时，completed 必须填写非空字符串 rework_response，逐项说明本轮修改与复验情况。
文档模式 commit_sha 留空，artifact_paths 列出本轮 artifacts 内的项目相对路径，document_artifacts 按相同顺序列出每项的 path、sha256 和 size（字节），保留 summary、test_evidence 和 verification_rounds。其他任务按原规则提交。

文档任务交付要求如下。请交付可编辑的 Office 原件。说明书、手册和一般文档用 Word（.docx），数据表用 Excel（.xlsx），演示汇报用 PowerPoint（.pptx）。未指定格式时默认 Word。仅在明确要求时附加 PDF，不能只交 PDF。不要交付 Markdown（.md）、HTML、TXT 或 CSV。禁止仅修改后缀。首次派发及退回返工均包含交付要求。调度器先检查整批文件，格式不符返回 DOCUMENT_FORMAT_UNSUPPORTED，缺少可编辑原件返回 OFFICE_DOCUMENT_REQUIRED。Office 原件及 PDF 不受单文件 20 MiB 限制，仍需通过内容、解压安全和总存储配额检查。
