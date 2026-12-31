#!/bin/bash
# 仅复演自拟资料。无真实样本入口，不安装调度，不接正式服务。
set -euo pipefail
if [[ $# -ne 0 ]]; then
  printf '%s\n' '用法为 bash scripts/verify_opc_drill.sh，仅使用内置样本。' >&2
  exit 2
fi
cd "$(dirname "$0")/.."
repo=$PWD
python="$repo/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  printf '%s\n' '请按 README 安装项目的后端开发依赖。' >&2
  exit 1
fi
umask 077
mkdir -p .agent-tmp/opc-acceptance
run=$(mktemp -d "$repo/.agent-tmp/opc-acceptance/drill.XXXXXXXX")
printf '%s\n' "隔离演练目录 $run"
mkdir -p "$run/data" "$run/proof"
export PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$repo"
export TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DATA_DIR="$run/data"
export TASK_CENTER_DATABASE_URL="sqlite:///$run/unused.sqlite"
unset TASK_CENTER_OPC_ENABLED TASK_CENTER_OPC_AUTOMATION TASK_CENTER_OPC_ADJUSTMENTS TASK_CENTER_SUBMISSION_GATE_FILE
unset TASK_CENTER_OPC_LOCAL_MODEL TASK_CENTER_OPC_LOCAL_PORT TASK_CENTER_OPC_LOCAL_API_KEY
unset DEVFLOW_OPC_HOST_TESTS DEVFLOW_OPC_PROOF DEVFLOW_OPC_SYNTHETIC PYTEST_ADDOPTS
unset DEVFLOW_OPC_BROWSER DEVFLOW_PERSONAL_BROWSER DEVFLOW_OFFICE_BROWSER
unset DEVFLOW_PLUGIN_BROWSER DEVFLOW_PLUGIN_E2E DEVFLOW_TEST_RECOGNITION
cd "$repo/backend"
team_tests=(tests/test_opc_team_baseline.py tests/test_opc_queries.py tests/test_opc_acceptance.py
  tests/test_handoff.py tests/test_handoff_web_guard.py tests/test_worker_handoff.py
  tests/test_team_flow.py tests/test_knowledge.py tests/test_opc_delivery.py)
run_suite() {
  local part=$1
  shift
  "$python" -m pytest -q -x -s -p no:cacheprovider --tb=short --basetemp="$run/$part-pytest" \
    --junitxml="$run/$part.xml" "$@" > "$run/$part.log" 2>&1 || {
      tail -25 "$run/$part.log" >&2
      return 1
    }
  tail -1 "$run/$part.log"
  "$python" - "$run/$part.xml" "$part" <<'CHECK'
import sys
import xml.etree.ElementTree as ET

tree = ET.parse(sys.argv[1])
cases = list(tree.iter("testcase"))
if not cases or any(tree.find(".//" + key) is not None for key in ("skipped", "error", "failure")):
    raise SystemExit("有未验证项，请检查测试报告")
if sys.argv[2] == "drill" and [c.get("name") for c in cases] != [
    "test_ten_orders[manual]", "test_ten_orders[runner]", "test_bounded_replay", "test_special_repair_replay"
]:
    raise SystemExit("十单、限定调整和专项返工未按顺序完成")
CHECK
}
run_suite before "${team_tests[@]}"
printf '%s\n' '正在串行演练。每两单后等待一个完整的限流窗口，再授权下一单。'
result=0
DEVFLOW_OPC_HOST_TESTS=1 DEVFLOW_OPC_SYNTHETIC=1 DEVFLOW_OPC_PROOF="$run/proof" \
  run_suite drill tests/opc_pilot_drill.py || result=$?
# 只改首稿内存副本，逐项验证漏项识别，不生成新业务单或回执。
if [[ $result -eq 0 ]]; then
  DEVFLOW_OPC_SYNTHETIC=1 DEVFLOW_OPC_PROOF="$run/proof" \
    run_suite omissions tests/opc_omission_drill.py || result=$?
fi
# 单独使用同批最终有效资料，每单各注入一个漏项并真实重走复核、返工和送验。
if [[ $result -eq 0 ]]; then
  DEVFLOW_OPC_SYNTHETIC=1 DEVFLOW_OPC_PROOF="$run/proof" \
    run_suite rework-matrix tests/opc_rework_drill.py || result=$?
fi
# 演练失败立即停止业务派发，仅对独立的原团队基线做复测。
run_suite after "${team_tests[@]}"
if [[ $result -ne 0 ]]; then exit "$result"; fi
"$python" - "$run" <<'CHECK'
from hashlib import sha256
from pathlib import Path
import json
import sys
import xml.etree.ElementTree as ET

root = Path(sys.argv[1])
def inventory(name):
    return sorted((t.get("classname"), t.get("name")) for t in ET.parse(root / (name + ".xml")).iter("testcase"))
if inventory("before") != inventory("after"):
    raise SystemExit("前后测试项不一致")
sources = {}
for group in ("manual", "runner", "bounded", "repair"):
    data = json.loads((root / "proof" / (group + ".json")).read_text(encoding="utf-8"))
    if not data.get("synthetic") or not data.get("team_equal"):
        raise SystemExit("合成输入或团队对照信息不完整")
    if group in ("manual", "runner"):
        sources[group] = {row["key"]: row["sources"] for row in data["rows"]}
if (sources["manual"] != sources["runner"] or len(sources["runner"]) != 10
        or sum(len(files) for files in sources["runner"].values()) != 32):
    raise SystemExit("两组演练未使用相同的十单、32 份输入")
baseline = Path.cwd().parent / "docs/opc-evidence/p3-drill.json"
if baseline.is_file():
    old = json.loads(baseline.read_text(encoding="utf-8"))
    if not old["synthetic"] or {row["key"]: row["sources"] for row in old["rows"]} != sources["runner"]:
        raise SystemExit("本次输入与上轮合成十单不一致，请核对输入，不能直接比较")
    print("已比对首次演练记录，32 份输入的 SHA-256 均相同。")
else:
    print("两组 32 份输入相同。缺少首次演练记录，未作跨轮比较。")
checks = json.loads((root / "proof" / "omissions.json").read_text(encoding="utf-8"))
if (len(inventory("omissions")) != 20 or checks["correctly_located"] != 20
        or not checks["original_files_unchanged"]):
    raise SystemExit("逐项删减复验不完整")
matrix = json.loads((root / "proof" / "rework-matrix.json").read_text(encoding="utf-8"))
if (len(inventory("rework-matrix")) != 10 or not matrix["synthetic"]
        or {r["key"] for r in matrix["rows"]} != {f"D{i:02}" for i in range(1, 11)}
        or any(not r["team_equal"] or r["decision"] != "pending" or r["counts"]["submissions"] != 1
               or r["counts"]["decisions"] != 0 for r in matrix["rows"])):
    raise SystemExit("十单自动返工复验不完整")
for row in matrix["rows"]:
    folder = root / "proof" / "rework-matrix" / row["key"]
    for field, name in (("before", "退回稿.docx"), ("after", "补齐稿-待验.docx")):
        if sha256((folder / name).read_bytes()).hexdigest() != row[field]:
            raise SystemExit("退回稿或补齐稿与登记的文件摘要不符")
print("演练结束。两组十单、限定调整、专项返工、20 次删项和 10 次自动返工复验通过，真实单和历史人工对照待补。")
CHECK
