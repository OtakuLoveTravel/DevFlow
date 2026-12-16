# F08 本地截图和录音识别复验

2026-12-16，在 macOS Apple Silicon 上使用隔离目录和合成资料，补充[原验证记录](verification-06.md)。通过进程内 FastAPI TestClient 登录临时 SQLite 中的测试成员，带 CSRF 请求[材料入口](../../backend/src/task_center/feature06.py)。未启动监听端口、访问线上服务、使用私人录音或真实账号。识别阶段不联网，网络仅用于取得发行包和模型。

## 实际结果

| 输入 | 核对结果 |
| --- | --- |
| 合成 PNG 与 JPEG，850 × 240 像素，黑字白底 | 经 `POST /api/v1/files` 上传本人来源附件，调用 `recognize_screenshot`。两种格式识别的“修复导出问题”和“DEVFLOW 2026”去空白后与原文一致。继续提取待办保留来源文字 |
| macOS Samantha，3.39 秒，英文数字 1 至 9 再到 0 | 经 `POST /api/v1/feature-06/recognize/audio` 得到 `one two three four five six seven eight nine zero`，逐词一致 |
| macOS 婷婷，6.53 秒，原文“请在周五之前修复导出问题。测试完成后通知产品经理。” | 去空白后实际返回“请在周五之前修复找出出问题测试完成后通知产品经理”。“导出”误为“找出出”，句号丢失。测试只核对时间和通知对象，保留本次实测偏差 |
| 静音与不完整音频 | 一秒静音返回空文本及手填标记。实测截去英文录音末尾一秒时，原实现返回成功并漏掉 nine、zero。现已在[识别服务](../../backend/src/task_center/recognition06.py)中先检查声明的最后一帧。缺一个字节或一秒均拒绝，返回 422 |
| 权限与保存 | 无权项目返回 403。识别结果设置 no-store。测试未创建任务，录音没有写入附件表。用户主动上传的图片保留为本人来源附件 |

**人工核对方法**　在[材料与知识](../../frontend/src/components/MaterialDrafts.vue)识别后，先对照原件检查动作、业务词、日期、姓名和否定词。在原文框将“找出出问题”改成“导出问题”，在“测试完成后”之前换行，再点「整理待办」。本次用修正后的两行原文调用 `extract_material`，返回两条待核对候选。逐条确认才保存草稿。所测两种语言分别指定对应模型，未验证混合语言自动选择。以上个例不能代表录音或复杂版式识别率。

## 环境与复验命令

- 使用已有 Python 3.13.18 解释器。Pillow 13.0.0、pytesseract 0.3.13、Vosk 0.3.44 及其所需依赖仅安装在仓库临时目录，未修改 .venv、全局软件或系统环境。
- Tesseract 5.5.5、Leptonica 1.87.0、libarchive、openjpeg、libb2 均取自 Homebrew 官方发行，解包前核对发行清单 SHA-256。使用本地已有图片动态库、随包 eng 和 [Tesseract 简中快速语言包](https://github.com/tesseract-ocr/tessdata_fast/blob/main/chi_sim.traineddata)。测试专用启动脚本仅设置临时动态库和语言包路径。独立复验时可将 DEVFLOW_TESSERACT 指向已安装且具备 chi_sim、eng 的程序。
- [Vosk 官方模型](https://alphacephei.com/vosk/models)中英文小包下载总计 85,104,685 字节，均通过 ZIP 完整性检查。本次英文 vosk-model-small-en-us-0.15.zip 的 SHA-256 为 `30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498`，中文 vosk-model-small-cn-0.22.zip 为 `3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba`。

以下命令复用本次临时依赖、模型和已合成的 WAV。若在其他机器复验，先准备上述本地依赖和语言包，修改字体及模型路径。用 macOS 内置 say 的 Samantha 语速 145 合成所列英文数字，Tingting 语速 140 合成所列中文原文，用 afconvert 转为 16 kHz、16 位、单声道 PCM WAV。未测试真实手机录音、浏览器音频解码、生产安装和并发吞吐。

```bash
d="$PWD/.agent-tmp/recognition-check"
export PYTHONDONTWRITEBYTECODE=1 PYTHON_DOTENV_DISABLED=1 TASK_CENTER_DATA_DIR="$d/db"
export PYTHONPATH="$d/packages:$PWD/backend/src" TMPDIR="$d/tmp" HOME="$d/home"
export DEVFLOW_TEST_RECOGNITION=1 DEVFLOW_TEST_FONT='/System/Library/Fonts/Hiragino Sans GB.ttc'
export DEVFLOW_TESSERACT="$d/ocr" DEVFLOW_TEST_DIGITS="$d/digits.wav"
export DEVFLOW_VOSK_MODEL="$d/vosk-model-small-en-us-0.15"
export DEVFLOW_TEST_CHINESE_MODEL="$d/vosk-model-small-cn-0.22" DEVFLOW_TEST_CHINESE_WAV="$d/zh.wav"
.venv/bin/python -m pytest --basetemp="$d/pytest" -p no:cacheprovider -q --tb=short -s \
  backend/tests/test_recognition_local.py backend/tests/test_recognition_validation.py backend/tests/test_material_drafts.py
```

[真实引擎测试](../../backend/tests/test_recognition_local.py)、[音频完整性测试](../../backend/tests/test_recognition_validation.py)和既有材料回归共 16 项通过。未启用可选测试及临时依赖时，12 项通过、4 项按设计跳过。未把模型、临时图片或音频加入源码。
