#!/bin/bash
# 只读本机已有 MLX 权重和仓库内的合成用例。没有外部文本、模型 URL 或正式库入口。
set -euo pipefail
umask 077
if [[ $# -lt 2 || $# -gt 3 || ! -x "${1:-}" || ! -f "${2:-}/config.json" || ( $# == 3 && "${3:-}" != "--pairs" && "${3:-}" != "--reading" ) ]]; then
  echo '用法为 bash scripts/verify_opc_semantics.sh 本机MLX环境/bin/python 本机权重目录 [--pairs|--reading]' >&2
  exit 2
fi
test_file=tests/opc_semantic_drill.py
flags=(-x)
if [[ "${3:-}" == "--pairs" ]]; then
  test_file=tests/opc_semantic_pairs.py
  flags=(--maxfail=12)
elif [[ "${3:-}" == "--reading" ]]; then
  test_file=tests/opc_semantic_reading.py
  flags=(--maxfail=6)
fi
interpreter="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
weights="$(cd "$2" && pwd)"
cd "$(dirname "$0")/.."
repo="$PWD"
python="$repo/.venv/bin/python"
mkdir -p .agent-tmp/opc-acceptance
run="$(mktemp -d "$repo/.agent-tmp/opc-acceptance/semantic.XXXXXXXX")"
mkdir -p "$run/data" "$run/proof" "$run/tmp"
printf '%s\n' "离线专项演练目录 $run"
cd backend
env -i PATH="$PATH" LANG="en_US.UTF-8" HOME="$run" TMPDIR="$run/tmp" \
  PYTHON_DOTENV_DISABLED=1 PYTHONPATH="$repo" PYTHONDONTWRITEBYTECODE=1 \
  TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DATA_DIR="$run/data" TASK_CENTER_DATABASE_URL="sqlite:///$run/unused.sqlite" \
  DEVFLOW_OPC_HOST_TESTS=1 DEVFLOW_OPC_SYNTHETIC=1 DEVFLOW_OPC_PROOF="$run/proof" OPC_MODEL_PYTHON="$interpreter" OPC_MODEL_DIR="$weights" \
  "$python" -m pytest -q "${flags[@]}" -s -p no:cacheprovider --tb=short --basetemp="$run/pytest" \
  --junitxml="$run/results.xml" "$test_file" 2>&1 | tee "$run/tests.log"
"$python" -I -B - "$run" "$test_file" <<'CHECK'
from pathlib import Path
import json
import sys
from xml.etree import ElementTree as ET

folder = Path(sys.argv[1])
cases = list(ET.parse(folder/"results.xml").iter("testcase"))
if sys.argv[2] in ("tests/opc_semantic_pairs.py", "tests/opc_semantic_reading.py"):
    reading = sys.argv[2] == "tests/opc_semantic_reading.py"
    report = json.loads((folder / "proof" / ("reading.json" if reading else "pairs.json")).read_text())
    rows = report["rows"]
    expected = ({f"L{i:02}" for i in range(1, 7)} if reading else
                {f"V{i:02}{side}" for i in range(1, 7) for side in "AB"})
    if (report["scope"] != "draft_only" or report["runner"] or report["receiver"] != "opc_local"
            or len(cases) != len(rows) or len(rows) != len(expected) or {r["key"] for r in rows} != expected
            or any(c.find(tag) is not None for c in cases for tag in ("error", "failure", "skipped"))
            or any(not r["passed"] or not r["team_model_equal"] or not r["draft_unchanged"] for r in rows)):
        raise SystemExit("草稿建议与预期不一致")
    print(("6 份多段资料" if reading else "6 组 12 条对照") + "均符合预期。未保存计划、发布或执行。")
    sys.exit(0)
evidence = json.loads((folder / "proof/evidence.json").read_text())
clean = [v for v in evidence["rows"] if not v["inject"]]
repairs = [v for v in evidence["rows"] if v["inject"]]
if (len(cases) != len(evidence["rows"]) or not cases
        or any(c.find(k) is not None for c in cases for k in ("error","failure","skipped"))):
    raise SystemExit("存在未核实的演练用例")
if (evidence["runner"] != "packaged_codex_loopback_mcp" or evidence["receiver"] != "opc_local"
        or len(clean) != len(repairs)+10 or [r["key"] for r in clean[10:]] != [r["key"] for r in repairs]
        or any(not r["team_equal"] or not r["team_model_equal"] or not r["pending_review"] for r in evidence["rows"])):
    raise SystemExit("复验范围或任务结果不一致")
print(f"正常 {len(clean)} 单，通过 {sum(len(v['checks']) for v in clean)} 项。"
      f"另对 {len(repairs)} 单逐单删项、退回、重查。全部停在待验，未向客户发送。")
CHECK
