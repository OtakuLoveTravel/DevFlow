"""本机十单复演。只使用内置合成输入，不读取外部样本，不测算真实收益。"""
from collections import Counter, deque
from contextlib import nullcontext
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from time import monotonic, sleep

from docx import Document
import pytest
from sqlalchemy import text

import opc_host
from opc_host import endpoint, stamp, team_snapshot, versions
from opc_samples import leased_task
from task_center.models import uid
from task_center.opc import events
from test_api import api_ctx  # noqa: F401
from test_opc_budget import budget
from test_opc_decisions import inbox, team_mail
from test_opc_delivery import review, submit
from test_opc_goals import API, ok, solo  # noqa: F401
from test_opc_grants import configure, fields, offer
from test_opc_host import facts
from test_opc_manual import approve, attach, current, operate, report, start
from test_opc_plans import reload_goal, save_plan
from test_opc_protocol import linked  # noqa: F401
from test_opc_resolutions import resolved

pytestmark = pytest.mark.skipif(
    os.getenv("DEVFLOW_OPC_HOST_TESTS") != "1" or os.getenv("DEVFLOW_OPC_SYNTHETIC") != "1",
    reason="只在专门的隔离十单演练中运行",
)

# 编号、虚构单位、登记版本、目标、核对对象、冲突的旧记录（如有）。两组共用同一份输入。
CASES = [
    ("D01", "青榆资料站", "2.1", "2.2", "归档目录与查询页", ""),
    ("D02", "白桦档案室", "2.1.25", "2.1.26", "批量归档与附件预览", ""),
    ("D03", "海棠工作室", "3.4.1", "3.5.0", "工单筛选与导出", "3.4.0"),
    ("D04", "杉木培训处", "5.7", "5.8", "课程检索与签到清单", ""),
    ("D05", "竹影资料库", "10.3.4", "10.3.10", "目录同步与全文索引", ""),
    ("D06", "云杉演示区", "1.9.9", "2.0.0", "演示账号与样例查询", ""),
    ("D07", "栀子协作站", "4.8", "4.9", "通知订阅与协作记录", "4.7"),
    ("D08", "银杏制表室", "7.10.2", "7.11.0", "制表预览与打印", ""),
    ("D09", "桐花样本库", "6.0", "6.0.1", "样本编号与筛选条件", ""),
    ("D10", "松岚资料室", "8.3.2", "8.4.0", "资料批注与历史版本", ""),
]
RETURNS = {
    "D04": ("B", ["S3", "S5", "S6"], "重新核对回退条件与检查表，重新出具本轮版本，保留回复。"),
    "D08": ("A", ["S1", "S3", "S4", "S5", "S6"], "重核原始版本来源，按原资料重新出具关联文件。"),
}
CUTS = {("D05", "S3"): "put_opc_output", ("D06", "S6"): "stop_opc_step"}
STEPS = ["S1", "S2", "S3", "S4", "S5", "S6"]
NAMES = {"checklist": "升级检查表", "rollback": "回退说明", "reply_draft": "回复草稿"}


class MeteredWire(opc_host.Wire):
    """只记录本机服务响应码与时间。绝不读取 HTTP 头、身份或请求参数。"""
    def __init__(self, app):
        super().__init__(app)
        self.statuses = Counter()
        self.recent = deque()
        self.peak = 0
        self.cut_replies = []

    async def __call__(self, scope, receive, send):
        first = None
        cut_count = len(self.cuts)
        async def count(msg):
            nonlocal first
            if msg["type"] == "http.response.start":
                status = msg["status"]
                if first is not None:
                    # 只在主动断开已成功的响应后，底层框架可能尝试再次写错误头。
                    # 它仍属于同一请求。单独核对此情况，不吞掉任何真正的 5xx。
                    self.cut_replies.append(dict(initial=int(first), repeated=int(status),
                                                 cuts=len(self.cuts) - cut_count,
                                                 operation=self.cuts[-1]["operation"] if self.cuts else None))
                    return await send(msg)
                first = status
                self.statuses[status] += 1
                t = monotonic()
                while self.recent and self.recent[0] <= t - 60:
                    self.recent.popleft()
                self.recent.append(t)
                self.peak = max(self.peak, len(self.recent))
                if status >= 400:
                    print("HTTP", dict(self.statuses), "WINDOW", len(self.recent), flush=True)
            await send(msg)
        await super().__call__(scope, receive, count)


def elapsed(a, b):
    result = (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
    assert result >= 0
    return round(result, 3)


def add_source(s, customer, folder, key, name, origin, focus):
    filename = f"{key}-{name}.txt"
    detail = {
        "登记表": "登记范围为" + focus + "，需保留核查清单与可恢复依据。",
        "实施记录": "上次交接记录涉及" + focus + "。实施窗口和联系人仍待确认。",
        "补充核验记录": "本轮核验已再次确认" + focus + "的起始版本，覆盖原有冲突记录。",
    }[name]
    content = f"{key} 合成{name}。当前版本 {origin}。{detail}仅准备资料，不得实施或对外发送。"
    (folder / filename).write_text(content, encoding="utf-8")
    item = s.material(name=filename, content=content, customer_id=customer, request_id=uid())
    assert item["version"] == 1 and item["sha256"] == sha256(content.encode()).hexdigest()
    return dict(id=item["id"], version=item["version"], location="第1页")


def approve_scope(s, g, host, log):
    g = operate(s, g, "approve-plan", confirmed=True, plan_digest=g["plan"]["fingerprint"], request_id=uid())
    if host:
        g = operate(s, g, "authorize", request_id=uid(), **fields(offer(s, g, devices=[host.device_id])))
        assert g["authorization"]["permitted"] and g["task"]["ai_execution_confirmed"]
        scope = g["authorization"]["scope"]
        assert scope["devices"] == [host.device_id] and scope["level"] == "fixed" and scope["concurrency"] == 1
        assert scope["max_minutes"] == 120 and scope["max_attempts"] == 12
    else:
        assert not g["task"]["ai_execution_confirmed"]
    grant = g["authorization"]["history"][0]
    assert grant["action"] == ("authorized" if host else "approved")
    log.append(dict(action=grant["action"], version=grant["version"], at=grant["at"],
                    plan=g["plan"]["fingerprint"], materials=[r["name"] for r in g["materials"]],
                    scope="本机单设备固定流程，最多120分钟、12次" if host else "手动逐步，未授权自动执行"))
    return g


def manual_document(kind, g, origin, target, edition):
    doc = Document()
    doc.add_heading(NAMES[kind], 0)
    doc.add_paragraph(f"合成手动对照 · 第 {edition} 版 · 只做资料准备")
    doc.add_paragraph(f"拟从 {origin} 升级到 {target}，尚未实施。")
    if kind != "reply_draft":
        doc.add_paragraph("起始版本依据为" + "、".join(
            f"M{i} {m['name']} 第1页" for i, m in enumerate(g["materials"], 1)))
    doc.add_paragraph({
        "checklist": "事前核对范围、窗口与备份可恢复性。事后复核版本、关键流程与数据，异常时停止。",
        "rollback": "回退条件为关键流程中断、数据不一致或窗口超时。停下并报负责人审批，核对备份，按批准手册恢复并复核。",
        "reply_draft": "仅供核对的回复草稿，未对外发送。请确认窗口、备份与变更前后数据核对安排。",
    }[kind])
    if kind == "checklist":
        doc.add_heading("客户专项核查", 1)
        for row in g["plan"]["special_checks"]:
            doc.add_paragraph("□    " + row["line"])
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def manual_step(s, g, code, origin, target):
    g = start(s, g, code, request_id=uid())
    if code == "S6":
        return submit(s, g, request_id=uid())
    for kind in {"S3": ["checklist", "rollback"], "S4": ["reply_draft"]}.get(code, []):
        body = manual_document(kind, g, origin, target, current(g, code)["attempt"]["generation"])
        g = attach(s, g, code, kind, body, request_id=uid())
    extra = dict(version_from=origin, version_to=target, note="按本轮有效来源第1页核实起始版本。") if code == "S1" else {}
    g = report(s, g, code, request_id=uid(), **extra)
    return approve(s, g, code, request_id=uid())


def automatic_step(s, g, host, key, code, faults):
    cut = CUTS.get((key, code))
    if cut:
        host.wire.drop = [cut]
        interrupted = host.scan(cut=True)
        assert interrupted["code"] == "NETWORK_ERROR"
        stopped = host.job()["process"]
        assert stopped["stopped"] and host.wire.cuts[-1]["committed"]
        assert host.wire.cuts[-1]["operation"] == cut and not host.wire.drop
        snapshot = facts(s, g)
        assert snapshot["files"] == (1 if code == "S3" else 3) and snapshot["submissions"] == int(code == "S6")
        s.factory.kw["bind"].dispose()
    result = host.scan()
    assert result["state"] == "stopped" and result["code"] == code and result["exit_code"] == 0
    assert host.timeline[-1]["step"] == code and host.timeline[-1]["receipt"]
    if cut:
        assert result["reconciled"] and host.job()["process"] == stopped
        faults.append(dict(operation=cut, at=host.wire.cuts[-1]["at"], recovered=True, before=snapshot))
    return reload_goal(s, g)


def inspect_delivery(s, g, folder, origin, target, round_no):
    assert g["task"]["status"] == "pending_review" and not g["task"]["ai_execution_confirmed"]
    assert not g["delivery_gaps"] and len(g["submissions"]) == round_no
    item = g["submissions"][0]
    assert not item["decision"] and item["round"] == round_no
    dest = folder / f"v{round_no}"
    dest.mkdir()
    checks = item["manifest"]["special_checks"]
    reviews = item["manifest"]["special_review"]
    focus, = [case[4] for case in CASES if case[0] == folder.name]
    assert checks == g["plan"]["special_checks"] and [c["subject"] for c in checks] == focus.split("与")
    assert len(checks) == len(reviews) == 2
    assert all(c["sources"] == [f"M{i+1}" for i in range(len(g["materials"]))] for c in checks)
    hashes = {}
    for file in item["manifest"]["files"]:
        kind = file["kind"]
        assert kind in NAMES and kind not in hashes
        response = s.web.get(API + "/goals/" + g["id"] + "/files/" + file["id"])
        assert response.is_success and sha256(response.content).hexdigest() == file["sha256"]
        assert s.web.get("/api/v1/files/" + file["id"] + "/download").status_code in (403, 404)
        paragraphs = [p.text for p in Document(BytesIO(response.content)).paragraphs]
        body = "\n".join(paragraphs)
        if kind == "checklist":
            for check, verdict in zip(checks, reviews, strict=True):
                assert verdict["passed"] and verdict["id"] == check["id"] and verdict["sha256"] == file["sha256"]
                assert check["action"] and check["action"] in check["line"] and check["subject"] in check["line"]
                assert body.count(check["line"]) == 1
                index = int(verdict["location"].removeprefix("段落 ")) - 1
                assert paragraphs[index] == "□    " + check["line"]
        else:
            assert not any(c["line"] in body or c["subject"] in body for c in checks)
        assert origin in body and target in body
        if kind == "reply_draft":
            assert "尚未实施" in body and "草稿" in body
        else:
            assert all(m["name"] in body for m in g["materials"]) and "备份" in body
        if kind == "rollback":
            assert "回退" in body
        assert all(other[0] not in body for other in CASES if other[0] != folder.name)
        (dest / (NAMES[kind] + ".docx")).write_bytes(response.content)
        hashes[kind] = file["sha256"]
    assert set(hashes) == set(NAMES)
    return dict(round=round_no, at=item["created_at"], delivery=item["delivery_id"], files=hashes,
                special_checks=checks, special_review=reviews, plan=g["plan"]["fingerprint"],
                sources={f"M{i}": dict(name=m["name"], version=m["version"], location=m["location"], sha256=m["sha256"])
                         for i, m in enumerate(g["materials"], 1)})


def measurements(s, g, grants, deliveries, conflict, host, completed):
    with s.factory() as db:
        args = dict(goal=g["id"])
        attempts = [dict(r) for r in db.execute(text(
            "SELECT code, generation, mode, started_at, updated_at FROM opc_attempts "
            "WHERE goal_id=:goal ORDER BY started_at, code"), args).mappings()]
        answers = db.scalar(text("SELECT count(*) FROM opc_answers a JOIN opc_decisions d "
                                 "ON d.id=a.decision_id WHERE d.goal_id=:goal"), args)
    # 退回会刷新原步骤的 updated_at。串行性使用当时回执的完成时刻，保留最终变更时间供复核。
    for item, done in zip(attempts, completed, strict=True):
        assert item["code"] == done["code"] and item["started_at"] == done["started_at"]
        assert done["at"] <= item["updated_at"]
        item["completed_at"] = done["at"]
    first = attempts[:6]
    assert len(first) == 6 and {r["code"] for r in first} == set(STEPS)
    assert all(r["mode"] == ("auto" if host else "manual") for r in attempts)
    assert all(a["completed_at"] <= b["started_at"] for a, b in zip(attempts, attempts[1:]))
    assert answers == int(conflict)
    assert sum(1 for r in g["authorization"]["history"] if r["action"] == "approved") == len(grants)
    assert sum(1 for r in g["authorization"]["history"] if r["action"] == "authorized") == (len(grants) if host else 0)
    assert grants[0]["at"] <= first[0]["started_at"] <= first[-1]["started_at"] <= deliveries[0]["at"]
    wait = elapsed(first[0]["completed_at"], grants[1]["at"]) if conflict else 0
    costs = budget(s, g)
    assert not costs["actual"]
    return dict(first_seconds=elapsed(grants[0]["at"], deliveries[0]["at"]),
                first_start_lag=elapsed(grants[0]["at"], first[0]["started_at"]),
                pause_seconds=wait, answers=answers, extra_plan_approvals=int(conflict),
                extra_grants=int(conflict and bool(host)), transfers=0,
                manual_starts=sum(a["mode"] == "manual" for a in first),
                manual_checks=sum(a["mode"] == "manual" and a["code"] != "S6" for a in first),
                rework_steps=len(attempts) - len(first), attempts=attempts, cost=None,
                unknown_charges=costs["unknown"], pending_charges=costs["pending"])


def exercise(s, host, case, directory, protected):
    key, name, origin, target, focus, old = case
    folder = directory / key
    folder.mkdir()
    customer = s.post("/spaces/" + s.space["id"] + "/customers", name=name, request_id=uid())["id"]
    title = f"客户{name}从 {origin} 升级到 {target}，准备检查表、回退说明与回复草稿"
    (folder / "资料单.txt").write_text("自拟合成样例，仅本机准备资料，禁止实施或外发。\n" + title + "\n", encoding="utf-8")
    refs = [add_source(s, customer, folder, key, "登记表", origin, focus),
            add_source(s, customer, folder, key, "实施记录", old or origin, focus)]
    g = s.goal(customer_id=customer, title=title, materials=refs, source_id=uid(), request_id=uid())
    save_plan(s, g, request_id=uid())
    g = operate(s, reload_goal(s, g), "publish", request_id=uid())
    task_id = g["task"]["id"]
    grants, faults, deliveries, completed = [], [], [], []
    g = approve_scope(s, g, host, grants)

    def advance(g, codes):
        for code in codes:
            if host:
                g = automatic_step(s, g, host, key, code, faults)
            else:
                g = manual_step(s, g, code, origin, target)
            done = current(g, code)["attempt"]
            assert done["state"] == "passed"
            completed.append(dict(code=code, at=done["updated_at"], started_at=done["started_at"]))
            assert g["task"]["id"] == task_id and g["customer"]["id"] == customer
            assert g["task"]["assignee_id"] == g["task"]["acceptor_id"] == "alice"
            assert set(g["external"].values()) == {"not_recorded"}
            assert team_snapshot(s, protected[0]) == protected[1] and team_mail(s) == protected[2]
            assert s.web.get("/api/v1/tasks/" + task_id).status_code == 404
        return g

    def idle():
        if host:
            events.cycle(s.factory)
            assert host.run("scan")["state"] == "idle"

    if old:
        assert len(inbox(s)["items"]) == 1
        g = advance(g, ["S2"])
        idle()
        saved = current(g, "S2")["attempt"]["id"]
        assert len(g["decisions"]) == 1 and g["decisions"][0]["independent"] == ["S2"]
        ref = add_source(s, customer, folder, key, "补充核验记录", origin, focus)
        g = resolved(s, g, "evidence", ref, rid=uid())
        assert not g["task"]["ai_execution_confirmed"] and not inbox(s)["items"]
        idle()
        g = approve_scope(s, g, host, grants)
        g = advance(g, ["S1", "S3", "S4", "S5", "S6"])
        assert current(g, "S2")["attempt"]["id"] == saved
    else:
        g = advance(g, STEPS)
    idle()
    assert facts(s, g)["decisions"] == 0
    deliveries.append(inspect_delivery(s, g, folder, origin, target, 1))
    if key in RETURNS:
        criterion, redo, why = RETURNS[key]
        original = g
        g = review(s, g, "reject", [criterion], opinion=why, request_id=uid())
        assert not g["task"]["ai_execution_confirmed"]
        idle()
        g = approve_scope(s, g, host, grants)
        g = advance(g, redo)
        idle()
        assert g["submissions"][1]["manifest"] == original["submissions"][0]["manifest"]
        assert g["submissions"][1]["decision"] == "reject" and facts(s, g)["decisions"] == 1
        for code in STEPS:
            same = current(original, code)["attempt"]["id"] == current(g, code)["attempt"]["id"]
            assert same == (code not in redo)
        deliveries.append(inspect_delivery(s, g, folder, origin, target, 2))
        assert deliveries[0]["delivery"] != deliveries[1]["delivery"]
    pending = key == "D10"
    if not pending:
        g = review(s, g, opinion="演练账号已核对当前资料，仅测试流程。", request_id=uid())
        assert g["task"]["status"] == "accepted"
    for entry, record in zip(reversed(g["submissions"]), deliveries, strict=True):
        record.update(decision=entry["decision"] or "pending", decided_at=entry["decided_at"])
    counts = facts(s, g)
    assert counts["tasks"] == counts["starts"] == 1 and counts["submissions"] == len(deliveries)
    assert counts["decisions"] == len(deliveries) - int(pending) and counts["pending"] == int(pending)
    assert counts["open_slots"] == counts["active"] == counts["calls"] == 0
    assert counts["attempts"] == 6 + (len(RETURNS[key][1]) if key in RETURNS else 0)
    assert counts["received"] == (counts["attempts"] if host else 0)
    assert counts["files"] == 3 + {"D04": 2, "D08": 3}.get(key, 0)
    assert not inbox(s)["items"] and not g["task"]["ai_execution_confirmed"]
    assert set(g["external"].values()) == {"not_recorded"}
    assert team_snapshot(s, protected[0]) == protected[1] and team_mail(s) == protected[2]
    sources = {f.name: sha256(f.read_bytes()).hexdigest() for f in sorted(folder.glob("*.txt"))}
    assert len(sources) == len(set(sources.values())) == (4 if old else 3)
    previous = json.loads((opc_host.ROOT / "docs/opc-evidence/p3-drill.json").read_text(encoding="utf-8"))
    old_row, = [r for r in previous["rows"] if r["key"] == key]
    assert old_row["sources"] == sources and old_row["focus"] == focus
    receipts = [a["receipt"] for a in host.timeline[-counts["attempts"]:]] if host else []
    return dict(key=key, name=name, origin=origin, target=target, focus=focus, old=old, sources=sources,
                task=g["task"]["number"], grants=grants, faults=faults, deliveries=deliveries, counts=counts, receipts=receipts,
                metrics=measurements(s, g, grants, deliveries, bool(old), host, completed),
                criterion=RETURNS[key][0] if key in RETURNS else None, state=g["task"]["status"])


@pytest.mark.parametrize("mode", ["manual", "runner"])
def test_ten_orders(linked, mode, monkeypatch):
    monkeypatch.setattr(opc_host, "Wire", MeteredWire)
    s = linked
    root = Path(os.environ["DEVFLOW_OPC_PROOF"])
    directory = root / mode
    directory.mkdir(mode=0o700)
    before = versions()
    team, _, _ = leased_task(s.factory)
    protected = (team["id"], team_snapshot(s, team["id"]), team_mail(s))
    assert protected[1]["task_leases"]
    rows, delays = [], []
    started = stamp()
    with endpoint(s) if mode == "runner" else nullcontext(None) as host:
        if not host:
            configure(s)
        for n, case in enumerate(CASES, start=1):
            # 每两单留出完整滑动窗口。前单停机并已验收，后单尚未建单或授权。
            # 不修改共享 MCP 每个凭据每分钟 240 次的限制，也不挪动业务时钟。
            if host and n in (3, 5, 7, 9):
                delay = max(0, 61 - (monotonic() - host.wire.recent[-1]))
                print("PACE", case[0], round(delay, 3), flush=True)
                start_wait = monotonic()
                sleep(delay)
                delays.append(dict(before=case[0], seconds=round(monotonic() - start_wait, 3)))
            row = exercise(s, host, case, directory, protected)
            rows.append(row)
            totals = ok(s.web.get(API + "/business"))
            assert totals["goals"] == n and totals["deliveries"] == sum(len(x["deliveries"]) for x in rows)
            assert totals["accepted"] == sum(x["state"] == "accepted" for x in rows)
            print("VERIFIED", mode, row["key"], row["task"], row["state"], flush=True)
        assert len({r["task"] for r in rows}) == 10
        assert len({d["delivery"] for r in rows for d in r["deliveries"]}) == 12
        assert sum(r["counts"]["attempts"] for r in rows) == 68
        if host:
            packets = [json.loads(p.read_text()) for p in host.dir.rglob("input.json")]
            assert len(packets) == 68
            for packet in packets:
                assert ("special_checks" in packet) == (packet["code"] in ("S3", "S5"))
                if packet["code"] == "S3":
                    assert not packet["materials"] and not packet["title"]
                if packet["code"] == "S5":
                    assert packet["fresh_session"] and all(not v["result"] for v in packet["predecessors"].values())
            assert host.wire.peak <= 240 and set(host.wire.statuses).issubset({200, 202})
            assert len(host.wire.cut_replies) <= 2
            assert all(r["initial"] == 200 and r["repeated"] == 500 and r["cuts"] == 1
                       and r["operation"] in CUTS.values() for r in host.wire.cut_replies)
            assert len({r["operation"] for r in host.wire.cut_replies}) == len(host.wire.cut_replies)
            assert len(host.timeline) == len({r["receipt"] for r in host.timeline}) == 68
            assert all(a["process"]["ended_at"] <= b["process"]["started_at"]
                       for a, b in zip(host.timeline, host.timeline[1:]))
            assert host.wire.calls["submit_result"] == 0 and len(host.wire.cuts) == 2
            assert host.wire.calls["get_opc_step_receipt"] == 2 and not host.wire.drop
    assert versions() == before
    if host:
        manual = json.loads((root / "manual.json").read_text(encoding="utf-8"))
        assert manual["version"] == before
        for a, b in zip(manual["rows"], rows, strict=True):
            assert a["key"] == b["key"] and a["sources"] == b["sources"]
            assert [x["decision"] for x in a["deliveries"]] == [x["decision"] for x in b["deliveries"]]
    evidence = dict(synthetic=True, real_cases=0, historical_controls=0, mode=mode, version=before,
                    start=started, finish=stamp(), team_equal=True, rows=rows, loopback_stopped=bool(host),
                    requests=dict(host.wire.calls) if host else {}, pacing=delays,
                    secondary_headers_after_cut=host.wire.cut_replies if host else [],
                    peak_http_per_minute=host.wire.peak if host else None,
                    statuses={str(int(k)): v for k, v in host.wire.statuses.items()} if host else {})
    (root / (mode + ".json")).write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")


def test_bounded_replay(linked, monkeypatch):
    """另用 D09 的情景验证本人限定范围内自主加步。单列，不并入十单和首版分母。"""
    from test_opc_roles import change

    s = linked
    monkeypatch.setattr(opc_host, "Wire", MeteredWire)
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS", "1")
    root = Path(os.environ["DEVFLOW_OPC_PROOF"])
    key, name, origin, target, focus, _ = CASES[8]
    folder = root / "bounded" / key
    folder.mkdir(mode=0o700, parents=True)
    before = versions()
    team, _, _ = leased_task(s.factory)
    saved, mail = team_snapshot(s, team["id"]), team_mail(s)
    with endpoint(s) as host:
        change(s, "writer", v=2, limit_minutes=18)
        change(s, "writer", v=3, limit_minutes=25)
        change(s, "manager", v=2, ceiling="bounded")
        customer = s.post("/spaces/" + s.space["id"] + "/customers", name=name, request_id=uid())["id"]
        title = f"客户{name}从 {origin} 升级到 {target}，准备检查表、回退说明与回复草稿"
        (folder / "资料单.txt").write_text("限定调整复演，不纳入十单。仅准备资料。\n" + title, encoding="utf-8")
        refs = [add_source(s, customer, folder, key, "登记表", origin, focus + "，以台账为准"),
                add_source(s, customer, folder, key, "实施记录", origin, focus + "，已完成独立复核")]
        g = s.goal(customer_id=customer, title=title, materials=refs, source_id=uid(), request_id=uid())
        save_plan(s, g, request_id=uid())
        g = operate(s, reload_goal(s, g), "publish", request_id=uid())
        prior = g["plan"]
        g = operate(s, g, "approve-plan", confirmed=True, plan_digest=prior["fingerprint"], request_id=uid())
        preview = offer(s, g, level="bounded", devices=[host.device_id],
                        reorder=True, extra_check=True, alternate_writer=3)
        rule = preview["scope"]["adjustment"]
        assert rule["read_only_step"] == "Q1" and not rule["additional_permissions"]
        g = operate(s, g, "authorize", request_id=uid(), **fields(preview))
        grant = g["authorization"]["fingerprint"]
        assert g["authorization"]["permitted"]
        sequence = ["S2", "S1", "Q1", "S3", "S4", "S5", "S6"]
        for code in sequence:
            g = automatic_step(s, g, host, key, code, [])
            assert g["plan"]["fingerprint"] == rule["proposed_digest"] and g["plan"]["previous_id"] == prior["id"]
            assert g["authorization"]["fingerprint"] == grant
            assert g["plan"]["role_versions"]["writer"] == 3
            assert team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
            assert s.web.get("/api/v1/tasks/" + g["task"]["id"]).status_code == 404
        assert len(host.timeline) == len({r["receipt"] for r in host.timeline}) == 7
        assert all(a["process"]["ended_at"] <= b["process"]["started_at"]
                   for a, b in zip(host.timeline, host.timeline[1:]))
        inputs = [json.loads(p.read_text()) for p in host.dir.rglob("input.json")]
        assert len(inputs) == 7
        q, = [r for r in inputs if r["code"] == "Q1"]
        assert q["tools"] == ["read_source", "cite"] and len(q["materials"]) == 2
        assert not current(g, "Q1")["attempt"]["files"] and not q["title"]
        assert all(r["role_version"] == 3 for r in inputs if r["role"] == "writer")
        assert g["submissions"][0]["evidence_index"]["A"]["steps"] == ["S1", "Q1", "S3", "S5"]
        assert host.run("scan")["state"] == "idle"
        entry = inspect_delivery(s, g, folder, origin, target, 1)
        assert facts(s, g) == dict(tasks=1, starts=1, attempts=7, files=3, received=7, open_slots=0,
                                   active=0, pending=1, submissions=1, decisions=0, calls=0)
        assert set(g["external"].values()) == {"not_recorded"} and not budget(s, g)["actual"]
        assert set(host.wire.statuses).issubset({200, 202})
        evidence = dict(synthetic=True, separate=True, version=before, task=g["task"]["number"],
                        scenario=key, from_plan=prior["fingerprint"], authorized_plan=rule["proposed_digest"],
                        actual_plan=g["plan"]["fingerprint"], same_grant=True, sequence=sequence,
                        receipts=[r["receipt"] for r in host.timeline], authorizations=1, tools=q["tools"],
                        version_before=prior["role_versions"]["writer"], version_after=g["plan"]["role_versions"]["writer"],
                        writer_before=prior["roles"]["writer"]["limit_minutes"],
                        writer_after=g["plan"]["roles"]["writer"]["limit_minutes"],
                        delivery=entry, decision="pending", cost=None, team_equal=True)
    assert versions() == before and team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
    (root / "bounded.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERIFIED bounded", key, evidence["task"], sequence, flush=True)


def incomplete_draft_cli(host):
    """只在隔离的首稿工作副本漏排末项，保留独立的原版复核员和返工程序。"""
    copy = host.root / "incomplete-draft"
    cli = opc_host.unpack(copy)
    path = Path("backend/src/task_center/agent_runner/opc_document.py")
    worker = copy / path
    worker.rename(worker.with_name("original.py"))
    worker.write_text("""from base64 import b64decode, b64encode
from docx import Document
from io import BytesIO
from pathlib import Path
import json, runpy, sys

packet = json.load(sys.stdin)
assert packet["code"] == "S3" and packet["generation"] == 1
work = runpy.run_path(str(Path(__file__).with_name("original.py")))["work"]
result = work(packet)
doc = Document(BytesIO(b64decode(result["files"]["checklist"])))
line, = [p for p in doc.paragraphs if packet["special_checks"][-1]["line"] in p.text]
line._element.getparent().remove(line._element)
buf = BytesIO()
doc.save(buf)
result["files"]["checklist"] = b64encode(buf.getvalue()).decode("ascii")
print(json.dumps(result))
""", encoding="utf-8")
    return cli


def test_special_repair_replay(linked, monkeypatch):
    """另跑 D02。仅在隔离副本首轮文档生成时漏排一行。平台、复核员与重做均保持原样。"""
    from test_opc_roles import change

    s = linked
    monkeypatch.setattr(opc_host, "Wire", MeteredWire)
    monkeypatch.setenv("TASK_CENTER_OPC_ADJUSTMENTS", "1")
    root = Path(os.environ["DEVFLOW_OPC_PROOF"])
    key, name, origin, target, focus, _ = CASES[1]
    folder = root / "repair" / key
    folder.mkdir(mode=0o700, parents=True)
    before = versions()
    team, _, _ = leased_task(s.factory)
    saved, mail = team_snapshot(s, team["id"]), team_mail(s)
    with endpoint(s) as host:
        change(s, "manager", v=2, ceiling="bounded")
        customer = s.post("/spaces/" + s.space["id"] + "/customers", name=name, request_id=uid())["id"]
        title = f"客户{name}从 {origin} 升级到 {target}，准备检查表、回退说明与回复草稿"
        (folder / "资料单.txt").write_text("自拟合成样例，仅本机准备资料，禁止实施或外发。\n" + title + "\n", encoding="utf-8")
        refs = [add_source(s, customer, folder, key, tag, origin, focus) for tag in ("登记表", "实施记录")]
        old_row = json.loads((opc_host.ROOT / "docs/opc-evidence/p3-drill.json").read_text(encoding="utf-8"))["rows"][1]
        assert old_row["key"] == key
        assert old_row["sources"] == {f.name: sha256(f.read_bytes()).hexdigest() for f in folder.glob("*.txt")}
        g = s.goal(customer_id=customer, title=title, materials=refs, source_id=uid(), request_id=uid())
        save_plan(s, g, request_id=uid())
        g = operate(s, reload_goal(s, g), "publish", request_id=uid())
        g = operate(s, g, "approve-plan", confirmed=True, plan_digest=g["plan"]["fingerprint"], request_id=uid())
        preview = offer(s, g, level="bounded", devices=[host.device_id], quality_rework=True)
        g = operate(s, g, "authorize", request_id=uid(), **fields(preview))
        grant = g["authorization"]["fingerprint"]
        assert g["authorization"]["scope"]["quality_rework"] and g["authorization"]["scope"]["concurrency"] == 1

        # 在首次 S3 的测试副本中，先用同版工作进程生成完整文档，再删去 Z02，之后才登记摘要和上传。
        path = Path("backend/src/task_center/agent_runner/opc_document.py")
        baseline = (host.root / "bundle" / path).read_bytes()
        cli = incomplete_draft_cli(host)
        sequence = ["S1", "S2", "S3", "S4", "S5", "S3", "S5", "S6"]
        for index, code in enumerate(sequence):
            original_cli = host.cli
            try:
                if index == 2:
                    host.cli = cli
                g = automatic_step(s, g, host, key, code, [])
            finally:
                host.cli = original_cli
            assert team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
            assert set(g["external"].values()) == {"not_recorded"}
            if index == 4:
                h, = g["quality"]["history"]
                assert h["mode"] == "auto" and h["issue"]["rule"] == "special_missing"
                assert h["kept"] == ["S1", "S2", "S4"] and h["affected"] == ["S3", "S5", "S6"]
                assert not g["submissions"] and current(g, "S3")["state"] == "returned"
                assert [v["passed"] for v in h["issue"]["special_review"]] == [True, False]
                assert h["issue"]["expected"] == g["plan"]["special_checks"][1]["line"]
                response = s.web.get(API + "/goals/" + g["id"] + "/files/" + h["issue"]["file_id"])
                assert response.is_success and sha256(response.content).hexdigest() == h["issue"]["sha256"]
                body = "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)
                assert "批量归档" in body and "附件预览" not in body
                (folder / "故意漏项-已退回.docx").write_bytes(response.content)
            if index < 7:
                assert not g["submissions"] and g["authorization"]["fingerprint"] == grant
        assert (host.root / "bundle" / path).read_bytes() == baseline and versions() == before
        packets = [json.loads(p.read_text()) for p in host.dir.rglob("input.json")]
        repair, = [p for p in packets if "repair_ids" in p]
        assert repair["code"] == "S3" and repair["generation"] == 2 and repair["repair_ids"] == ["Z02"]
        assert "Z02" in current(g, "S3")["attempt"]["result"]["summary"]
        assert len({r["receipt"] for r in host.timeline}) == 8
        assert [r["generation"] for r in host.timeline] == [1, 1, 1, 1, 1, 2, 2, 1]
        assert all(a["process"]["ended_at"] <= b["process"]["started_at"] for a, b in zip(host.timeline, host.timeline[1:]))
        assert host.run("scan")["state"] == "idle"
        h, = g["quality"]["history"]
        entry = inspect_delivery(s, g, folder, origin, target, 1)
        assert entry["files"]["checklist"] != h["issue"]["sha256"] and g["quality"]["used"] == 1
        assert facts(s, g) == dict(tasks=1, starts=1, attempts=8, files=5, received=8, open_slots=0,
                                   active=0, pending=1, submissions=1, decisions=0, calls=0)
        assert not g["task"]["ai_execution_confirmed"] and set(host.wire.statuses).issubset({200, 202})
        evidence = dict(synthetic=True, separate=True, scenario=key, version=before, task=g["task"]["number"],
                        grant=grant, authorizations=1, trigger="测试副本首轮 S3 刻意删除 Z02", issue=h["issue"],
                        affected=h["affected"], kept=h["kept"], mode=h["mode"], used=g["quality"]["used"],
                        repair_ids=repair["repair_ids"],
                        sequence=sequence, delivery=entry, decision="pending", cost=None, team_equal=True,
                        receipts=[{k: r[k] for k in ("step", "generation", "receipt", "stopped")} for r in host.timeline])
    assert versions() == before and team_snapshot(s, team["id"]) == saved and team_mail(s) == mail
    (root / "repair.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERIFIED repair", key, evidence["task"], sequence, flush=True)
