"""对十张合成单的最终有效资料逐单复验自动退回。每单用独立临时库，不并入正常送验计数。"""
from base64 import b64decode, b64encode
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from docx import Document
import pytest

from opc_host import team_snapshot
from opc_samples import leased_task
from task_center.agent_runner import opc_steps
from test_api import api_ctx  # noqa: F401
from test_opc_decisions import team_mail
from test_opc_goals import solo  # noqa: F401
from test_opc_grants import approval, authorize
from test_opc_host import facts
from test_opc_manual import current, endpoint, operate
from test_opc_plans import reload_goal, save_plan
from test_opc_protocol import linked  # noqa: F401
from test_opc_quality import generations, sequence
from test_opc_roles import change
from test_opc_runner import ready, tick
from test_opc_schedule import turn

pytestmark = pytest.mark.skipif(
    os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1" or not os.getenv("DEVFLOW_OPC_PROOF"),
    reason="仅对已完成十单演练中的合成资料注入漏项",
)


@pytest.fixture(scope="module")
def matrix():
    proof = Path(os.environ["DEVFLOW_OPC_PROOF"]).resolve()
    assert proof.name == "proof" and proof.parent.name.startswith("drill.")
    assert proof.parent.parent == Path(__file__).resolve().parents[2] / ".agent-tmp/opc-acceptance"
    registry = json.loads((proof / "runner.json").read_text(encoding="utf-8"))
    assert registry["synthetic"] and registry["real_cases"] == 0 and registry["team_equal"]
    assert [row["key"] for row in registry["rows"]] == [f"D{i:02}" for i in range(1, 11)]
    results = []
    yield proof, registry["rows"], results
    if len(results) == 10:
        payload = dict(synthetic=True, separate=True, transport="in_process_mcp", real_cases=0,
                       injected="每单首次文档生成后、登记前删去一条，奇数单 Z01、偶数单 Z02",
                       rows=results)
        (proof / "rework-matrix.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")


def retain_checklist(s, g, folder, file_id, digest, *, missing=None):
    """从单据的个人下载接口取原件，核对正文和摘要后保留对照，不能经团队入口读取。"""
    response = s.web.get(endpoint(g, "files/" + file_id))
    assert response.is_success and sha256(response.content).hexdigest() == digest
    assert s.web.get("/api/v1/files/" + file_id + "/download").status_code in (403, 404)
    paragraphs = [p.text for p in Document(BytesIO(response.content)).paragraphs]
    for item in g["plan"]["special_checks"]:
        expected = 0 if item["id"] == missing else 1
        assert paragraphs.count("□    " + item["line"]) == expected
    target = folder / ("退回稿.docx" if missing else "补齐稿-待验.docx")
    with target.open("xb") as stream:
        stream.write(response.content)
    return paragraphs


@pytest.mark.parametrize("number", range(1, 11))
def test_rework_from_each_orders_effective_materials(linked, monkeypatch, matrix, number):
    s = linked
    proof, rows, results = matrix
    row = rows[number - 1]
    first = row["deliveries"][0]
    key = f"D{number:02}"
    missing = "Z01" if number % 2 else "Z02"
    assert key == row["key"]
    folder = proof / "runner" / key
    copies = proof / "rework-matrix" / key
    copies.mkdir(parents=True)
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS", "1")
    team, _, _ = leased_task(s.factory)
    saved, mail = team_snapshot(s, team["id"]), team_mail(s)
    ctx, device = ready(s)
    change(s, "manager", v=2, ceiling="bounded")
    customer = s.post("/spaces/" + s.space["id"] + "/customers", name=row["name"], request_id="sample")["id"]
    refs = []
    for alias, source in first["sources"].items():
        assert source["name"] in {key + "-" + name + ".txt" for name in ("登记表", "实施记录", "补充核验记录")}
        raw = (folder / source["name"]).read_bytes()
        assert sha256(raw).hexdigest() == row["sources"][source["name"]] == source["sha256"]
        stored = s.material(request_id=alias, customer_id=customer, name=source["name"], content=raw.decode("utf-8"))
        refs.append(dict(id=stored["id"], version=stored["version"], location=source["location"]))
    original = (folder / "资料单.txt").read_bytes()
    assert sha256(original).hexdigest() == row["sources"]["资料单.txt"]
    g = s.goal(customer_id=customer, title=original.decode().splitlines()[1], materials=refs)
    save_plan(s, g)
    g = operate(s, reload_goal(s, g), "publish")
    assert g["plan"]["special_checks"] == first["special_checks"]
    g = authorize(s, approval(s, g), devices=[device], level="bounded", quality_rework=True)
    grant = g["authorization"]["fingerprint"]
    original_process = opc_steps.run_process
    passes = []

    def leave_one_out(path, packet):
        evidence, product = original_process(path, packet)
        assert evidence["stopped"] and evidence["exit_code"] == 0
        passes.append((packet["code"], packet["generation"], deepcopy(packet.get("repair_ids", []))))
        if packet["code"] == "S3" and packet["generation"] == 1:
            check, = [c for c in packet["special_checks"] if c["id"] == missing]
            doc = Document(BytesIO(b64decode(product["files"]["checklist"])))
            line, = [p for p in doc.paragraphs if p.text == "□    " + check["line"]]
            line._element.getparent().remove(line._element)
            buf = BytesIO()
            doc.save(buf)
            product["files"]["checklist"] = b64encode(buf.getvalue()).decode("ascii")
        return evidence, product

    monkeypatch.setattr(opc_steps, "run_process", leave_one_out)
    first_pass = ["S1", "S2", "S3", "S4", "S5"]
    repeat = ["S3", "S5", "S6"]
    for code in first_pass + repeat:
        sequence(s, ctx, code)
        g = reload_goal(s, g)
        assert team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
        assert set(g["external"].values()) == {"not_recorded"}
        if code != "S6":
            assert not g["submissions"] and g["authorization"]["fingerprint"] == grant
        if len(passes) == 5:
            h, = g["quality"]["history"]
            assert h["issue"]["rule"] == "special_missing" and h["mode"] == "auto"
            assert [v["id"] for v in h["issue"]["special_review"] if not v["passed"]] == [missing]
            assert current(g, "S3")["state"] == "returned" and not g["decisions"]
            retain_checklist(s, g, copies, h["issue"]["file_id"], h["issue"]["sha256"], missing=missing)

    assert [p[0] for p in passes] == first_pass + repeat
    assert [p[2] for p in passes if p[2]] == [[missing]] and passes[5] == ("S3", 2, [missing])
    assert generations(g) == dict(S1=1, S2=1, S3=2, S4=1, S5=2, S6=1)
    event, = g["quality"]["history"]
    assert event["kept"] == ["S1", "S2", "S4"] and event["affected"] == repeat
    assert g["quality"]["used"] == 1 and g["task"]["status"] == "pending_review"
    submission, = g["submissions"]
    manifest = submission["manifest"]
    fixed, = [f for f in manifest["files"] if f["kind"] == "checklist"]
    assert not submission["decision"] and fixed["sha256"] != event["issue"]["sha256"]
    assert manifest["special_checks"] == first["special_checks"]
    assert [v["id"] for v in manifest["special_review"]] == ["Z01", "Z02"]
    assert all(v["passed"] and v["sha256"] == fixed["sha256"] for v in manifest["special_review"])
    paragraphs = retain_checklist(s, g, copies, fixed["id"], fixed["sha256"])
    for check, review in zip(manifest["special_checks"], manifest["special_review"], strict=True):
        index = int(review["location"].removeprefix("段落 ")) - 1
        assert index >= 0 and paragraphs[index] == "□    " + check["line"]
    assert team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
    counts = facts(s, g)
    assert counts == dict(tasks=1, starts=1, attempts=8, files=5, received=8, open_slots=0,
                          active=0, pending=1, submissions=1, decisions=0, calls=0)
    assert not turn(s) and tick(ctx)["state"] == "idle"
    results.append(dict(key=key, task=g["task"]["number"], removed=missing, trigger=event["issue"]["rule"],
                        reported=event["issue"]["location"], before=event["issue"]["sha256"], after=fixed["sha256"],
                        steps=passes, kept=event["kept"], authorization_count=1, team_equal=True, counts=counts,
                        submitted_review=manifest["special_review"], decision="pending"))
