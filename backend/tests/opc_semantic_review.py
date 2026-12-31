"""在内存副本逐项删减、重复或改动正文，使用实机 S5 的原始输入重新复核。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

from docx import Document
import pytest

from opc_omission_drill import checklist
from opc_semantic_samples import CASES
from task_center.agent_runner.opc_document import work
from task_center.files import validate_and_parse


KEYS = [f"D{i:02}" for i in range(1, 11)] + [item.key for item in CASES]
pytestmark = pytest.mark.skipif(
    os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1" or not os.getenv("DEVFLOW_OPC_PROOF"),
    reason="只读本机刚完成的合成语义复验原件",
)


@pytest.fixture(scope="module")
def review_materials():
    proof = Path(os.environ["DEVFLOW_OPC_PROOF"]).resolve()
    assert proof.name == "proof" and proof.parent.name.startswith("semantic.")
    assert proof.parent.parent == Path(__file__).resolve().parents[2] / ".agent-tmp/opc-acceptance"
    raw = json.loads((proof/"evidence.json").read_text(encoding="utf-8"))
    assert raw["synthetic"] and raw["real_cases"] == 0 and raw["offline"]
    records = {r["key"]: r for r in raw["rows"] if not r["inject"]}
    assert set(records) == set(KEYS)
    packets = {}
    for temp in (proof.parent/"pytest").glob("test_offline_check_and_deliver*"):
        if temp.is_symlink():
            continue
        for src in (temp/"local-pilot/work").rglob("input.json"):
            packet = json.loads(src.read_text(encoding="utf-8"))
            if packet["code"] == "S5" and packet["generation"] == 1 and packet["round"] == 1:
                assert packet["fresh_session"]
                digest = checklist(packet)["sha256"]
                assert digest not in packets
                packets[digest] = packet
    output = []
    yield proof, records, packets, output
    if len(output) == len(records):
        n = sum(len(r["checks"]) for r in records.values())
        assert all(len(r["faults"]) == 4 * len(records[r["case"]]["checks"]) + 1 for r in output)
        summary = dict(synthetic=True, mode="memory_only", files=len(output), original_items=n,
                       missing=n, duplicate=n, wrong_action=n, wrong_sources=n, unplanned=len(records),
                       correctly_rejected=4*n+len(records), originals_unchanged=True, results=output)
        (proof/"review-faults.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def alter(content, item, fault):
    doc = Document(BytesIO(content))
    if fault == "unplanned":
        doc.add_paragraph("□    Z99 ｜ 未经确认的额外事项")
    else:
        paragraph, = [p for p in doc.paragraphs if p.text == "□    "+item["line"]]
        if fault == "missing":
            paragraph._element.getparent().remove(paragraph._element)
        elif fault == "duplicate":
            doc.add_paragraph(paragraph.text)
        elif fault == "wrong_action":
            paragraph.text = paragraph.text.replace(item["action"], "只记录名称。")
        elif fault == "wrong_sources":
            paragraph.text = paragraph.text.replace("依据 "+"、".join(item["sources"])+"。", "依据 M99。")
        else:
            raise AssertionError(fault)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def verify_rejection(path, packet, copy, item, fault):
    digest = sha256(copy).hexdigest()
    assert digest != checklist(packet)["sha256"]
    altered = deepcopy(packet)
    checklist(altered).update(sha256=digest, text=validate_and_parse(path.name, copy)[1])
    result = work(altered)["result"]
    findings = result["special_review"]
    assert [v["id"] for v in findings] == [c["id"] for c in packet["special_checks"]]
    assert all(v["sha256"] == digest for v in findings)
    assert [v["id"] for v in findings if not v["passed"]] == ([item["id"]] if item else [])
    a, b, c = (result["verdicts"][code] for code in "ABC")
    assert a["passed"] and c["passed"] and not b["passed"]
    issue = b["issue"]
    expected = "special_mismatch" if fault in ("wrong_action", "wrong_sources") else "special_"+fault
    assert issue["kind"] == "checklist" and issue["sha256"] == digest and issue["rule"] == expected
    if item:
        assert issue["expected"] == item["line"] and item["id"] in issue["location"]
    else:
        assert "Z99" in issue["location"]
    return dict(id=item["id"] if item else "Z99", fault=fault, rule=expected,
                location=issue["location"], copy=digest)


@pytest.mark.parametrize("key", KEYS)
def test_semantic_review_rechecks_every_line(review_materials, key):
    proof, records, packets, output = review_materials
    row = records[key]
    path = proof/"clean"/key/"首稿-待验.docx"
    original = path.read_bytes()
    digest = sha256(original).hexdigest()
    assert digest == row["checklist"]
    packet = packets[digest]
    assert packet["special_checks"] == row["checks"]
    assert checklist(packet)["text"] == validate_and_parse(path.name, original)[1]
    initial = work(packet)["result"]
    assert all(v["passed"] for v in initial["verdicts"].values())
    assert initial["special_review"] == row["reviews"]
    faults = []
    for item in row["checks"]:
        for fault in ("missing", "duplicate", "wrong_action", "wrong_sources"):
            copy = alter(original, item, fault)
            faults.append(verify_rejection(path, packet, copy, item, fault))
    extra = alter(original, None, "unplanned")
    faults.append(verify_rejection(path, packet, extra, None, "unplanned"))
    assert path.read_bytes() == original and work(packet)["result"] == initial
    output.append(dict(case=key, original=digest, faults=faults))
