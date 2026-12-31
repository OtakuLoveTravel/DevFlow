"""对原十单的真实首稿逐段删项。所有删改只发生在内存中，不写回交付、计划或回执。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from docx import Document
import pytest

from task_center.agent_runner.opc_document import work
from task_center.files import validate_and_parse

pytestmark = pytest.mark.skipif(
    os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1" or not os.getenv("DEVFLOW_OPC_PROOF"),
    reason="只对本机刚完成的合成演练进行逐项遗漏复验",
)


def checklist(packet):
    row, = [r for r in packet["predecessors"]["S3"]["files"] if r["kind"] == "checklist"]
    return row


@pytest.fixture(scope="module")
def first_drafts():
    proof = Path(os.environ["DEVFLOW_OPC_PROOF"]).resolve()
    assert proof.name == "proof" and proof.parent.name.startswith("drill.")
    assert proof.parent.parent == Path(__file__).resolve().parents[2] / ".agent-tmp/opc-acceptance"
    registry = json.loads((proof / "runner.json").read_text(encoding="utf-8"))
    assert registry["synthetic"] and registry["real_cases"] == 0 and registry["team_equal"]
    # 从同一轮带摘要的 S5 输入中取回实际版本、来源和文档，不根据样例名称另写一份期望清单。
    packets = {}
    for folder in (proof.parent / "drill-pytest").glob("test_ten_orders_runner_*"):
        if folder.is_symlink():
            continue
        for source in (folder / "local-pilot/work").rglob("input.json"):
            packet = json.loads(source.read_text(encoding="utf-8"))
            if packet["code"] == "S5" and packet["round"] == 1:
                assert packet["fresh_session"] and packet["generation"] == 1
                digest = checklist(packet)["sha256"]
                assert digest not in packets
                packets[digest] = packet
    assert len(packets) == len(registry["rows"]) == 10
    samples = {}
    for row in registry["rows"]:
        delivery = row["deliveries"][0]
        doc = proof / "runner" / row["key"] / "v1" / "升级检查表.docx"
        raw = doc.read_bytes()
        digest = sha256(raw).hexdigest()
        assert delivery["files"]["checklist"] == digest
        packet = packets.pop(digest)
        assert checklist(packet)["text"] == validate_and_parse(doc.name, raw)[1]
        assert packet["special_checks"] == delivery["special_checks"]
        assert [v["subject"] for v in packet["special_checks"]] == row["focus"].split("与")
        result = work(packet)["result"]
        assert all(v["passed"] for v in result["verdicts"].values())
        assert result["special_review"] == delivery["special_review"]
        samples[row["key"]] = (packet, raw, doc)
    results = []
    yield samples, results
    if len(results) == 20:
        assert len({(row["case"], row["removed"]) for row in results}) == 20
        payload = dict(synthetic=True, mode="memory_only", original_files_unchanged=True,
                       run_count=len(results), correctly_located=len(results), results=results)
        (proof / "omissions.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@pytest.mark.parametrize("case,offset", [(f"D{n:02}", i) for n in range(1, 11) for i in (0, 1)])
def test_each_item_missing_alone_is_detected(first_drafts, case, offset):
    samples, results = first_drafts
    original, raw, path = samples[case]
    packet = deepcopy(original)
    removed = packet["special_checks"][offset]
    doc = Document(BytesIO(raw))
    paragraph, = [p for p in doc.paragraphs if p.text == "□    " + removed["line"]]
    paragraph._element.getparent().remove(paragraph._element)
    buffer = BytesIO()
    doc.save(buffer)
    body = buffer.getvalue()
    digest = sha256(body).hexdigest()
    assert digest != checklist(original)["sha256"]
    checklist(packet).update(text=validate_and_parse(path.name, body)[1], sha256=digest)
    result = work(packet)["result"]
    findings = result["special_review"]
    assert len(findings) == 2 and all(row["sha256"] == digest for row in findings)
    assert [row["id"] for row in findings if not row["passed"]] == [removed["id"]]
    assert findings[1 - offset]["passed"] and findings[1 - offset]["location"].startswith("段落 ")
    assert result["verdicts"]["A"]["passed"] and result["verdicts"]["C"]["passed"]
    assert not result["verdicts"]["B"]["passed"]
    defect = result["verdicts"]["B"]["issue"]
    assert defect["sha256"] == digest and defect["kind"] == "checklist" and defect["rule"] == "special_missing"
    assert defect["expected"] == removed["line"] and removed["id"] in defect["location"]
    assert raw == path.read_bytes()
    results.append(dict(case=case, removed=removed["id"], subject=removed["subject"], rule=defect["rule"],
                        detected=defect["location"], original=checklist(original)["sha256"], copy=digest,
                        kept=findings[1 - offset]["id"]))
