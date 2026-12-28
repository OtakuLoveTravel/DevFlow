# 本地成果格式

在项目根目录执行本技能的 `scripts/context.py --complete`，通过标准输入传入 UTF-8 JSON。只写本轮实际结果。命令核对当前目录、会话和授权，自动填写执行编号、会话、需求摘要和当前代码提交，原子写入本轮结果。返回 `recorded` 后停止写入，由调度器自动送验。

```json
{"summary":"修正导出遗漏的筛选条件","test_evidence":"核对导出文件与页面的筛选结果一致"}
```

- `summary` 写清实际交付。验收退回时逐项说明修改和复验，可另填 `rework_response`。
- `test_evidence` 记录实际验证及限制。可附 `verification_rounds`，每项包含命令 `command`、整数退出码 `exit_code` 和实际结果 `result`。最后一次失败时修复后复验，不补造成功记录。
- 按[交付前审校](delivery-review.md)核对本轮成果。可在 `delivery_review` 中记录审校和未核实项。
- `artifact_paths` 是待上传文件相对项目根的路径列表，最多 20 个。文档和独立说明任务只提交本轮输出目录中的文件。调度器计算文件大小和摘要。可用 `links` 记录相关链接。
- 普通目录模式 `folder-v1` 的 `changed_files` 列出本轮新增或修改的文件相对路径。执行器仅核对这些文件的本机摘要，不将其作为附件上传。
- Git 仓库有代码变更时先验证并在本地提交。独立文档、独立说明和未改代码的工单、需求无需制造空提交。

暂时的网络、命令或测试错误可重试。确实无法推进时，将下列格式通过标准输入交给 `scripts/context.py --blocked`。只写一段 1 至 1000 字符的真实原因，脚本校验当前任务与会话绑定并原子写入。已登记后停止代码操作，不再送验。旧版完整 JSON 仍可读取。

```json
{"summary":"客户未提供脱敏样本，需项目负责人补充一份包含跨月记录的导出文件。"}
```

请交付可编辑的 Office 原件。说明书、手册和一般文档用 Word（.docx），数据表用 Excel（.xlsx），演示汇报用 PowerPoint（.pptx）。未指定格式时默认 Word。仅在明确要求时附加 PDF，不能只交 PDF。不要交付 Markdown（.md）、HTML、TXT 或 CSV。禁止仅修改后缀。首次派发及退回返工均包含交付要求。调度器先检查整批文件，格式不符返回 DOCUMENT_FORMAT_UNSUPPORTED，缺少可编辑原件返回 OFFICE_DOCUMENT_REQUIRED。Office 原件及 PDF 不受单文件 20 MiB 限制，仍需通过内容、解压安全和总存储配额检查。
