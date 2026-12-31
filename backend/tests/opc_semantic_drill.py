"""按需运行的真实离线推理复验，输入只来自仓库的虚构样例。正常演练和漏项注入分别计数。"""
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
import selectors
import secrets
import subprocess
from time import monotonic

import pytest

from opc_host import endpoint, team_snapshot, versions
from opc_pilot_drill import CASES as ORIGINAL, add_source, incomplete_draft_cli
from opc_rework_drill import retain_checklist
from opc_samples import leased_task
from opc_semantic_samples import CASES, Sample
from task_center.opc.semantics import ACTIONS
from test_api import api_ctx  # noqa: F401
from test_opc_budget import budget
from test_opc_decisions import team_mail
from test_opc_goals import solo  # noqa: F401
from test_opc_grants import approval, authorize
from test_opc_host import facts
from test_opc_manual import current, operate
from test_opc_plans import preview, reload_goal, save_plan
from test_opc_protocol import linked  # noqa: F401
from test_opc_quality import generations
from test_opc_roles import change, profiles
from test_opc_schedule import turn
from test_opc_semantics import check_info, check_path, decision


ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1" or not os.getenv("OPC_MODEL_DIR"),
                                reason="只在明确指定的隔离目录使用本机 MLX 权重")
SAMPLES = {**{d[0]: d for d in ORIGINAL}, **{c.key: c for c in CASES}}


@pytest.fixture(scope="module")
def model_service():
    proof = Path(os.environ["DEVFLOW_OPC_PROOF"]).resolve()
    assert proof.name == "proof" and proof.parent.name.startswith("semantic.")
    assert proof.parent.parent == ROOT / ".agent-tmp/opc-acceptance"
    source = versions()
    model = Path(os.environ["OPC_MODEL_DIR"]).resolve(strict=True)
    python = os.environ["OPC_MODEL_PYTHON"]
    env = dict(HOME=str(proof.parent), PATH="/usr/bin:/bin", HF_HOME=str(proof.parent / "hf"),
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    weights = {}
    for p in sorted(model.glob("*.safetensors")):
        with p.open("rb") as stream:
            weights[p.name] = file_digest(stream, "sha256").hexdigest()
    assert weights
    child = subprocess.Popen([python, "-I", "-B", str(Path(__file__).with_name("opc_offline_model.py")),
                              "--synthetic-only", str(model)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             cwd=proof.parent, env=env, text=True)
    mp = pytest.MonkeyPatch()
    try:
        mp.setenv("TASK_CENTER_OPC_LOCAL_API_KEY", secrets.token_urlsafe(32))
        child.stdin.write(os.environ["TASK_CENTER_OPC_LOCAL_API_KEY"] + "\n")
        child.stdin.close()
        with selectors.DefaultSelector() as poll:
            poll.register(child.stdout, selectors.EVENT_READ)
            assert poll.select(120), "模型初始化超时"
        service = json.loads(child.stdout.readline())
        meta = dict(version=source, synthetic=True, real_cases=0, human_baselines=0, offline=True, model=service["name"],
                    weights=weights, mlx=service["mlx"], mlx_lm=service["mlx_lm"], docx=version("python-docx"),
                    receiver="opc_local", transport="loopback_chat_completions")
        yield proof, service, meta
        assert source == versions()
    finally:
        mp.undo()
        child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


@pytest.fixture(scope="module")
def local_model(model_service):
    proof, service, meta = model_service
    rows = []
    yield proof, service, rows
    data = dict(**meta, runner="packaged_codex_loopback_mcp",
                manual="脚本模拟同意、保存、审批和限定返工，不执行本人终验", rows=rows)
    (proof / "evidence.json").write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def configure(s, mp, model, *, role_version=2):
    mp.setenv("TASK_CENTER_OPC_LOCAL_MODEL", "local-test")
    mp.setenv("TASK_CENTER_OPC_LOCAL_PORT", str(model["port"]))
    ref, = [v for v in profiles(s)["planner_options"] if v["provider"] == "opc_local"]
    assert ref["host"] == f"127.0.0.1:{model['port']}" and ref["model"] == "local-test"
    change(s, "manager", v=role_version, planner="server", model_ref=ref["id"], ceiling="bounded")


def materialize(s, folder, item):
    if isinstance(item, Sample):
        refs = []
        for i, body in enumerate(item.materials, 1):
            filename = f"{item.key}-M{i}.txt"
            (folder / filename).write_text(body, encoding="utf-8")
            m = s.material(name=filename, request_id=f"M{i}", content=body)
            refs.append(dict(id=m["id"], version=m["version"], location="第1页"))
        return s.goal(title="从 2.1 升级到 2.2，准备检查表与回退说明", materials=refs)
    key, name, origin, target, focus, old = item
    customer = s.post("/spaces/"+s.space["id"]+"/customers", name=name, request_id="customer")["id"]
    title = f"客户{name}从 {origin} 升级到 {target}，准备检查表、回退说明与回复草稿"
    (folder / "资料单.txt").write_text("自拟合成样例，仅本机准备资料，禁止实施或外发。\n"+title+"\n", encoding="utf-8")
    refs = [add_source(s, customer, folder, key, "登记表", origin, focus),
            add_source(s, customer, folder, key, "实施记录", old or origin, focus)]
    if old:
        # 与原演练本人解决冲突后批准的有效范围相同，不把旧材料再次引入。
        refs = [add_source(s, customer, folder, key, "补充核验记录", origin, focus)]
    baseline, = [r for r in json.loads((ROOT/"docs/opc-evidence/p3-special.json").read_text(
        encoding="utf-8"))["rows"] if r["key"] == key]
    assert {p.name: sha256(p.read_bytes()).hexdigest() for p in folder.glob("*.txt")} == baseline["sources"]
    goal = s.goal(customer_id=customer, title=title, materials=refs)
    assert preview(s, goal)["special_checks"] == baseline["runner"]["deliveries"][0]["special_checks"]
    return goal


def score(item, baseline, plan):
    checks = plan.get("special_checks", [])
    if not isinstance(item, Sample):
        assert checks == baseline and len(checks) == 2
        return
    for ref, kind, word in item.expected:
        matches = [v for v in checks if word in v["subject"] and ref in v["sources"] and v["action"] == ACTIONS[kind]]
        assert len(matches) == 1, (item.key, ref, kind, word, checks)
    assert not any(word in v["subject"] for v in checks for word in item.excluded)
    assert sum(len(v["sources"]) for v in checks) == len(item.expected)
    assert len(checks) == len({(kind, word) for _, kind, word in item.expected})
    if item.uncertain:
        assert plan["check_analysis"]["review"]


@pytest.mark.parametrize("key,inject", [(k, False) for k in SAMPLES] + [(c.key, True) for c in CASES])
def test_offline_check_and_deliver(linked, monkeypatch, local_model, key, inject):
    s = linked
    proof, model, results = local_model
    folder = proof / ("repair" if inject else "clean") / key
    folder.mkdir(parents=True)
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS", "1")
    team, _, _ = leased_task(s.factory)
    before, inbox = team_snapshot(s, team["id"]), team_mail(s)
    initial = s.web.get("/api/v1/model-config")
    assert initial.is_success and "local-test" not in initial.text
    with endpoint(s) as host:
        run_order(s, monkeypatch, host, model, results, key, inject, folder)
    assert team_snapshot(s, team["id"]) == before and team_mail(s) == inbox
    assert initial.json() == s.web.get("/api/v1/model-config").json()
    results[-1]["team_model_equal"] = True
    (folder/"验算.json").write_text(json.dumps(results[-1], ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def run_order(s, monkeypatch, host, model, results, key, inject, folder):
    configure(s, monkeypatch, model)
    item = SAMPLES[key]
    g = materialize(s, folder, item)
    local = preview(s, g).get("special_checks", [])
    info = check_info(s, g)
    assert info["can_send"] and info["purpose"] == "special_checks" and info["recipient"]["provider"] == "opc_local"
    started = monotonic()
    result = s.post(check_path(g), **decision(info))
    duration = round(monotonic() - started, 3)
    assert s.post(check_path(g), **decision(info, request_id="replay")) == result
    assert 1 <= result["calls"] <= info["max_calls"] <= 2
    assert budget(s, g)["model_calls"] == result["calls"] and reload_goal(s, g) == g
    record = dict(key=key, inject=inject, files={p.name: sha256(p.read_bytes()).hexdigest()
                  for p in folder.glob("*.txt")}, label=item.name if isinstance(item, Sample) else item[1],
                  sources=[v["name"] for v in g["materials"]], rule_count=len(local),
                  calls=result["calls"], errors=result["errors"], elapsed=duration, usage=result["usage"],
                  status=result["status"], task=g["task"]["number"], fragments=list(info["summary"]["fragments"]))
    results.append(record)
    print("SEMANTIC", key, "repair" if inject else "clean", result["status"], duration, result["calls"], flush=True)
    assert result["status"] == "received" and result["usage"][-1]["counts"]["completion_tokens"] > 0
    plan = result["proposal"]
    record.update(analysis=plan["check_analysis"], checks=plan.get("special_checks", []))
    score(item, local, plan)
    save_plan(s, g, plan, proposal_id=result["id"], scope_reviewed=True)
    g = operate(s, reload_goal(s, g), "publish")
    g = authorize(s, approval(s, g), devices=[host.device_id], level="bounded", quality_rework=True)
    binding = g["authorization"]["fingerprint"]
    assert g["authorization"]["scope"]["concurrency"] == 1
    worker = Path("backend/src/task_center/agent_runner/opc_document.py")
    assert (host.root/"bundle"/worker).read_bytes() == (ROOT/worker).read_bytes()

    def advance(*steps):
        for step in steps:
            result = host.scan()
            assert result["state"] == "stopped" and result["code"] == step and result["exit_code"] == 0
            assert host.timeline[-1]["step"] == step and host.timeline[-1]["receipt"]
            if step != "S6":
                current_state = reload_goal(s, g)
                assert current_state["authorization"]["fingerprint"] == binding and not current_state["submissions"]
    advance("S1", "S2")
    if inject:
        removed = plan["special_checks"][-1]["id"]
        assert removed in {v["id"] for v in plan["check_analysis"]["evidence"]}
        # 独立测试副本删除一项，回执、文件摘要和随后复核仍走打包的原版 Runner。
        with monkeypatch.context() as injection:
            injection.setattr(host, "cli", incomplete_draft_cli(host))
            advance("S3")
        advance("S4", "S5")
        failed = reload_goal(s, g)
        event, = failed["quality"]["history"]
        assert not failed["submissions"] and current(failed, "S3")["state"] == "returned"
        assert event["mode"] == "auto" and event["issue"]["rule"] == "special_missing"
        assert [v["id"] for v in event["issue"]["special_review"] if not v["passed"]] == [removed]
        assert event["kept"] == ["S1","S2","S4"] and event["affected"] == ["S3","S5","S6"]
        assert failed["authorization"]["fingerprint"] == binding and not failed["decisions"]
        retain_checklist(s, failed, folder, event["issue"]["file_id"], event["issue"]["sha256"], missing=removed)
        record.update(removed=removed, rejected=event["issue"]["sha256"], kept=event["kept"])
        advance("S3", "S5", "S6")
    else:
        advance("S3", "S4", "S5", "S6")
    final = reload_goal(s, g)
    expected = 2 if inject else 1
    assert generations(final) == dict(S1=1, S2=1, S3=expected, S4=1, S5=expected, S6=1)
    assert final["quality"]["used"] == int(inject) and final["task"]["status"] == "pending_review"
    submission, = final["submissions"]
    manifest = submission["manifest"]
    assert manifest["special_checks"] == plan["special_checks"] and not submission["decision"]
    file, = [v for v in manifest["files"] if v["kind"] == "checklist"]
    assert file["sha256"] != record.get("rejected")
    body = retain_checklist(s, final, folder, file["id"], file["sha256"])
    if not inject:
        (folder / "补齐稿-待验.docx").rename(folder / "首稿-待验.docx")
    for check, report in zip(plan["special_checks"], manifest["special_review"], strict=True):
        assert report["id"] == check["id"] and report["passed"] and report["sha256"] == file["sha256"]
        position = int(report["location"].removeprefix("段落 ")) - 1
        assert position >= 0 and body[position] == "□    " + check["line"]
    assert (host.root/"bundle"/worker).read_bytes() == (ROOT/worker).read_bytes()
    assert set(final["external"].values()) == {"not_recorded"}
    counts = facts(s, final)
    assert counts == dict(tasks=1, starts=1, attempts=6+2*inject, files=3+2*inject, received=6+2*inject,
                          open_slots=0, active=0, pending=1, submissions=1, decisions=0, calls=1)
    assert not turn(s) and host.run("scan")["state"] == "idle"
    calls = host.wire.calls
    for action in ("claim_opc_step", "report_opc_step", "stop_opc_step"):
        assert calls[action] == len(host.timeline) == counts["attempts"]
    assert calls["submit_result"] == 0 and calls["put_opc_output"] == counts["files"]
    assert len({v["receipt"] for v in host.timeline}) == counts["attempts"]
    packets = [json.loads(p.read_text()) for p in host.dir.rglob("input.json")]
    assert len(packets) == counts["attempts"]
    for task in packets:
        assert "check_analysis" not in task and "fragments" not in task
        assert task.get("context_refs", []) == (record["analysis"]["context_refs"]
                                                if task["code"] in ("S1", "S3", "S5") else [])
    assert [p["repair_ids"] for p in packets if "repair_ids" in p] == ([[removed]] if inject else [])
    record.update(steps=[v["step"] for v in host.timeline], receipts=len(host.timeline))
    record.update(accepted_by_owner=False, pending_review=True, team_equal=True, counts=counts,
                  checklist=file["sha256"], reviews=manifest["special_review"])
