# 本地成果格式

在context.py返回的result_path写JSON，先写同目录临时文件再原子替换。run_id、requirements_sha256复制当前任务单，thread_id使用真实CODEX_THREAD_ID，CLI 使用监督进程传入的 DEVFLOW_WORKER_ID。

完成结果：status为completed；填写真实commit_sha、summary、test_evidence、verification_rounds（至少两轮，含command、exit_code为0、result及真实时间）、artifact_paths（本项目内待上传文件相对路径，无附件为空数组）和links。不得虚构验证或提交。调度器会复核当前HEAD、干净工作区、需求、授权及租约后上传并送验。

真实业务阻塞：status为blocked，填写相同身份字段和具体summary。不把可修正工具错误当业务阻塞。
