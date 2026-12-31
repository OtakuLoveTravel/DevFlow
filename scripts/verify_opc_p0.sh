#!/bin/bash
# 一人公司分阶段团队兼容验收。全程使用独立目录、临时 SQLite 和串行测试。
set -euo pipefail

full=0
batched=0
browser=0
p1=0
p2=0
p3=0
host=0
for option in "$@"; do
  case "$option" in
    --full) full=1 ;;
    --batched) full=1; batched=1 ;;
    --browser) browser=1 ;;
    --p1) p1=1 ;;
    --p2) p1=1; p2=1 ;;
    --p3) p1=1; p2=1; p3=1 ;;
    --host) host=1 ;;
    *) printf '%s\n' "用法：bash scripts/verify_opc_p0.sh [--p1|--p2|--p3] [--full|--batched] [--browser] [--host]" >&2; exit 2 ;;
  esac
done

cd "$(dirname "$0")/.."
repo=$PWD
python="$repo/.venv/bin/python"
bin="$repo/frontend/node_modules/.bin"
for tool in "$python" "$bin/vue-tsc" "$bin/vitest" "$bin/vite"; do
  if [[ ! -x "$tool" ]]; then printf '%s\n' "请按 README 安装本地依赖，尚缺 $tool" >&2; exit 1; fi
done
umask 077
mkdir -p .agent-tmp/opc-acceptance
run=$(mktemp -d "$repo/.agent-tmp/opc-acceptance/run.XXXXXXXX")
mkdir -p "$run/data" "$run/shots"
printf '%s\n' "日志、临时构建和合成截图保存在 $run"

export PYTHON_DOTENV_DISABLED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$repo"
export TASK_CENTER_DISABLE_SCHEDULER=1 TASK_CENTER_DATA_DIR="$run/data"
export TASK_CENTER_DATABASE_URL="sqlite:///$run/unused.sqlite"
unset TASK_CENTER_OPC_ENABLED TASK_CENTER_OPC_AUTOMATION TASK_CENTER_OPC_ADJUSTMENTS TASK_CENTER_SUBMISSION_GATE_FILE
unset TASK_CENTER_OPC_LOCAL_MODEL TASK_CENTER_OPC_LOCAL_PORT TASK_CENTER_OPC_LOCAL_API_KEY
unset DEVFLOW_OPC_HOST_TESTS DEVFLOW_OPC_PROOF
unset DEVFLOW_OPC_BROWSER DEVFLOW_PERSONAL_BROWSER DEVFLOW_OFFICE_BROWSER
unset DEVFLOW_PLUGIN_BROWSER DEVFLOW_PLUGIN_E2E DEVFLOW_TEST_RECOGNITION
cd "$repo/backend"
backend_tests=(tests/test_opc_{team_baseline,spaces,scope,queries,entry,acceptance}.py
  tests/test_migrations.py tests/test_platform_catalog.py tests/test_recovery.py
  tests/test_backup_retention.py tests/test_backup_import_sources.py tests/test_retention_policy.py)
frontend_tests=(tests/opc-{workspace,navigation}.test.ts tests/{viewer-navigation,compact-layout}.test.ts
  tests/{daily-reports,weekly-report-reading,report-toolbar-layout,current-report-subscription}.test.ts
  tests/{backup-operations,backup-retention,mobile-install-backup}.test.ts
  tests/{workflow-interactions,list-keyword-search,deployment-groups,implementation-display}.test.ts)
browser_tests=(tests/test_opc_browser.py tests/test_personal_browser.py tests/test_office_browser.py tests/test_rule_browser.py)
if [[ $p1 == 1 ]]; then
  backend_tests+=(tests/test_opc_{goals,roles,plans,manual,delivery,transfer}.py
    tests/test_api.py tests/test_files.py tests/test_file_preview.py tests/test_knowledge.py
    tests/test_flow_templates.py tests/test_team_flow.py tests/test_assistant_{draft_intent,staging}.py
    tests/test_confirmed_assistant_cards.py tests/test_member_task_authoring.py)
  frontend_tests+=(tests/opc-desk.test.ts tests/workbench.test.ts tests/personal-*.test.ts tests/organization-workbench.test.ts)
fi
if [[ $p1 == 1 || $full == 1 ]]; then
  browser_tests+=(tests/test_opc_business_browser.py tests/test_opc_p1_acceptance.py)
fi
if [[ $p2 == 1 ]]; then
  backend_tests+=(tests/test_opc_{planning,proposals,grants,events,schedule,protocol,leases,reports,runner,final,recovery}.py
    tests/test_agent_{oauth,runner,subscription}.py tests/test_devices.py tests/test_runner_resume.py
    tests/test_subscription_{autonomy,rework,setup,startup}.py tests/test_windows_subscription.py
    tests/test_{handoff,handoff_web_guard,worker_handoff,delivery_quality,delegated_delivery}.py
    tests/test_mcp.py tests/test_mcp_{ai_confirmation,member_actions,own_task_scope}.py
    tests/test_{codex_relay,relay_review,personal_agent_credentials,office_plugin_contract}.py)
  frontend_tests+=(tests/{device-access,plugin-device-version,plugin-install,flow-navigation,manager-workflow,project-workflow}.test.ts)
fi
if [[ $p2 == 1 || $full == 1 ]]; then
  browser_tests+=(tests/test_opc_automation_browser.py)
fi
if [[ $p3 == 1 ]]; then
  backend_tests+=(tests/test_opc_{decisions,resolutions,autonomy,budget,quality,special_checks,semantics,semantic_context,semantic_fallback,controls,oversight}.py)
  frontend_tests+=(tests/opc-{budget,oversight,special}.test.ts)
fi
if [[ $p3 == 1 || $full == 1 ]]; then
  browser_tests+=(tests/test_opc_control_browser.py)
fi
if [[ $full == 1 ]]; then
  backend_tests=(-rs)
  frontend_tests=(tests)
fi
if [[ $batched == 1 ]]; then
  # 大套件按文件分批，限制单进程常驻内存。收集列表与最终实际运行的用例逐个核对。
  "$python" -m pytest -q -p no:cacheprovider --collect-only > "$run/collected.txt"
  "$python" - "$run" <<'PY' 2>&1 | tee "$run/backend.log"
from collections import Counter
from pathlib import Path
import subprocess
import sys
from time import monotonic
import xml.etree.ElementTree as ET

run = Path(sys.argv[1])
start = monotonic()
names = [name.split("::", 1) for name in (run / "collected.txt").read_text().splitlines()
         if ".py::" in name and Path(name.split("::", 1)[0]).is_file()]
files = list(dict.fromkeys(path for path, _ in names))
def junit_name(path, test):
    name, bracket, params = test.partition("[")
    *classes, method = name.split("::")
    return ".".join([path[:-3].replace("/", "."), *classes]), method + bracket + params

expected = Counter(junit_name(path, test) for path, test in names)
if not expected:
    sys.exit("未收集到后端用例")
results = ET.Element("testsuites", name="OPC")
failed = False
for pos in range(0, len(files), 24):
    group = files[pos:pos + 24]
    folder = run / ("backend-" + str(pos // 24 + 1))
    xml = folder.with_suffix(".xml")
    print("串行复验", group[0], "至", group[-1], flush=True)
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider",
                           "--tb=short", "--basetemp=" + str(folder), "--junitxml=" + str(xml), *group])
    if proc.returncode not in (0, 1):
        sys.exit(proc.returncode)
    failed |= proc.returncode != 0
    results.extend(ET.parse(xml).getroot().findall("testsuite"))
ET.ElementTree(results).write(run / "backend.xml", encoding="utf-8", xml_declaration=True)
cases = results.findall(".//testcase")
actual = Counter((r.get("classname"), r.get("name")) for r in cases)
if expected != actual:
    print("少执行", list((expected - actual).items())[:5], "多执行", list((actual - expected).items())[:5])
    sys.exit("分批与整套收集结果不一致")
if failed or any(r.find("failure") is not None or r.find("error") is not None for r in cases):
    sys.exit("存在未通过的后端用例")
skips = sum(r.find("skipped") is not None for r in cases)
print(f"{len(cases) - skips} passed, {skips} skipped in {monotonic() - start:.2f}s")
PY
else
  "$python" -m pytest -q -p no:cacheprovider --tb=short --basetemp="$run/backend" \
    --junitxml="$run/backend.xml" "${backend_tests[@]}" 2>&1 | tee "$run/backend.log"
fi
cd "$repo/frontend"
"$bin/vue-tsc" --noEmit 2>&1 | tee "$run/types.log"
"$bin/vitest" run --maxWorkers=1 --no-file-parallelism "${frontend_tests[@]}" 2>&1 | tee "$run/frontend.log"
"$bin/vite" build --outDir "$run/dist" 2>&1 | tee "$run/build.log"

if [[ $browser == 1 ]]; then
  cd "$repo/backend"
  export DEVFLOW_OPC_BROWSER=1 DEVFLOW_PERSONAL_BROWSER=1 DEVFLOW_OFFICE_BROWSER=1
  export DEVFLOW_OPC_DIST="$run/dist" DEVFLOW_PERSONAL_DIST="$run/dist" DEVFLOW_OFFICE_DIST="$run/dist"
  export DEVFLOW_OPC_SHOTS="$run/shots" DEVFLOW_OFFICE_SHOTS="$run/shots"
  "$python" -m pytest -q -p no:cacheprovider --tb=short --basetemp="$run/browser" \
    --junitxml="$run/browser.xml" "${browser_tests[@]}" 2>&1 | tee "$run/browser.log"
fi
if [[ $host == 1 ]]; then
  cd "$repo/backend"
  mkdir -p "$run/proof"
  host_tests=(tests/test_opc_host.py)
  if [[ $p3 == 1 || $full == 1 ]]; then
    host_tests+=(tests/test_opc_matrix_host.py)
  fi
  DEVFLOW_OPC_HOST_TESTS=1 DEVFLOW_OPC_PROOF="$run/proof" \
    "$python" -m pytest -q -s -p no:cacheprovider --tb=short --basetemp="$run/host" \
      --junitxml="$run/host.xml" "${host_tests[@]}" 2>&1 | tee "$run/host.log"
fi
printf '%s\n' "所选范围验证通过，未改动运行中的服务。"
