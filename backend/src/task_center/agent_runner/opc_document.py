"""试点 G17 确定性文档技能。独立解释器只读本次 JSON，不继承对话或连接凭证。"""
from base64 import b64encode
from io import BytesIO
import json
import re
import sys
import unicodedata


class NeedsOwner(Exception):
    pass


def check(value):
    if not value:
        raise NeedsOwner()


def supplemental(text):
    """仅排除带单位的单个数值。未标单位的小数、多段版本或版号提示均保留为待核对。"""
    normalized = unicodedata.normalize("NFKC", text)
    values = re.sub(r"(?<![a-zA-Z0-9.])\d+\.\d+[ \t]*(?:[万亿]?元(?!数据)|%)", "", normalized)
    return not re.search(r"版本|版号|version|\d+\.\d+|(?:^|[^a-zA-Z])v\d+", values, re.I)


def source(materials, context=()):
    found=set()
    refs=[]
    for i,m in enumerate(materials,1):
        if f"M{i}" in context:
            check(supplemental(m["text"]))
            continue
        versions=re.findall(r"(?:起始版本|当前版本|版本)\s*[:：]?\s*[vV]?(\d{1,3}(?:\.\d{1,3}){1,2})(?![\d.])",m["text"])
        check(versions)
        found.update(versions)
        refs.append(f"{m['name']} v{m['version']} · {m['location']}")
    check(len(found)==1)
    return next(iter(found)),refs


def document(title,subtitle,sections,kind):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt,Cm,RGBColor
    doc=Document()
    section=doc.sections[0]
    section.page_width=Cm(21)
    section.page_height=Cm(29.7)
    section.left_margin=section.right_margin=Cm(2.3)
    section.top_margin=section.bottom_margin=Cm(2.3)
    def line(p,value,size,color,bold=False):
        p.paragraph_format.space_after=Pt(8)
        p.paragraph_format.line_spacing=1.35
        r=p.add_run(value)
        r.bold=bold
        r.font.name="Arial"
        r.font.color.rgb=RGBColor.from_string(color)
        r.font.size=Pt(size)
        r._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"),"Microsoft YaHei")
    meeting=kind=="document"
    line(section.header.paragraphs[0],(title if meeting else "升级资料")+"    /    待本人核对",9,"48716B")
    line(doc.add_paragraph(),title,23,"143D39",True)
    line(doc.add_paragraph(),subtitle,11,"41675F")
    for i,(heading,items) in enumerate(sections,1):
        p=doc.add_paragraph()
        p.paragraph_format.keep_with_next=True
        p.paragraph_format.space_before=Pt(10)
        line(p,f"{i:02d}    {heading}",14,"145D51",True)
        for item in items:
            line(doc.add_paragraph(),("□    " if kind=="checklist" else "")+item,11,"203639")
    line(section.footer.paragraphs[0],"供内部核对    ·    未对外发送" if meeting else
         "供内部核对    ·    尚未实施    ·    未向客户发送",9,"53736B")
    doc.core_properties.title=title
    doc.core_properties.author="DevFlow"
    stream=BytesIO()
    doc.save(stream)
    return b64encode(stream.getvalue()).decode("ascii")


def special_review(file, checks):
    """只检查登记的 Word 正文段落，标题、页眉、表外备注或只写关键词均不能替代核查动作。"""
    def compact(value):
        return re.sub(r"\s+", "", value).replace("｜", "|")

    rows = {}
    for line in file["text"].splitlines():
        paragraph = re.fullmatch(r"\[(段落 \d+)]\s*(?:□\s*)?(Z\d{2})(?!\d)(.*)", line)
        if paragraph:
            where, code, tail = paragraph.groups()
            rows.setdefault(code, []).append((where, compact(code + tail)))
    results = []
    issues = []
    for item in checks:
        code = item["id"]
        entries = rows.pop(code, [])
        rule = ""
        if not entries:
            rule, location = "special_missing", "检查表缺少 " + code
        elif len(entries) > 1:
            rule, location = "special_duplicate", f"{code} 重复，见{entries[0][0]}、{entries[1][0]}"
        elif entries[0][1] != compact(item["line"]):
            rule, location = "special_mismatch", f"{entries[0][0]} {code} 内容不符"
        else:
            location = entries[0][0]
        results.append(dict(id=code, passed=not rule, location=location, sha256=file["sha256"]))
        if rule:
            issues.append((rule, location, item["line"]))
    for code, entries in rows.items():
        issues.append(("special_unplanned", f"{entries[0][0]} {code} 不在计划中", "仅保留本版已确认的专项核查项"))
    return results, issues


def document_issue(docs,start,end,special_issues=()):
    """只返回当前文件上可复现的具体差异。禁止把任意意见当成新指令。"""
    def problem(key,kind,rule,location,expected):
        return key,dict(kind=kind,sha256=docs[kind]["sha256"],rule=rule,location=location,expected=expected)
    pairs=re.findall(r"计划版本\s*(\d+(?:\.\d+)+)\s*→\s*(\d+(?:\.\d+)+)",docs["rollback"]["text"])
    if pairs!=[(start,end)]:
        return problem("B","rollback","version_line","版本行",f"计划版本 {start} → {end}")
    if "备份" not in docs["checklist"]["text"]:
        return problem("B","checklist","backup","实施前","列明备份与恢复验证")
    if special_issues:
        return problem("B","checklist",*special_issues[0])
    if "回退" not in docs["rollback"]["text"]:
        return problem("B","rollback","rollback","回退条件","列明回退条件")
    if f"从 {start} 升级到 {end}" not in docs["reply_draft"]["text"]:
        return problem("C","reply_draft","reply_version","拟沟通内容",f"从 {start} 升级到 {end}")
    return None


def work(packet):
    code=packet["code"]
    sources=packet["materials"]
    deps=packet["predecessors"]
    out={}
    if (code=="D1" and packet["title"]=="编制通用手册"
            and packet["criteria"]==dict(A="交付一份通用手册，不含客户资料和具体版本")):
        check(not sources and not deps)
        out["document"]=document("通用手册","供本人复核，未实施",[
            ("准备资料",["明确适用范围、联系人、维护窗口与可用的备份记录。"]),
            ("核对条件",["核实操作授权与恢复依据。条件不满足时暂停，提交负责人复核。"]),
            ("验收与记录",["分别记录检查结果、异常和恢复结论。本手册不授权实施或对外发送。"])],"document")
        result=dict(summary="已按通用要求整理准备、检查和验收事项，不含客户信息和具体版本。")
    elif code=="D1":
        from datetime import date
        check(not sources and not deps and packet["criteria"]==dict(A="列出会议议题和日期"))
        match=re.fullmatch(r"整理会议目录[，,]\s*(\d{4})年(\d{1,2})月(\d{1,2})日[，,]\s*议题[：: ]+\s*([^，,\r\n]{1,100})",packet["title"])
        check(match and match[4].strip())
        try:
            event=date(*(int(x) for x in match.groups()[:3]))
        except ValueError:
            raise NeedsOwner() from None
        topic=match[4].strip()
        out["document"]=document("会议目录","待本人核对",[
            ("会议日期",[event.isoformat()]),("会议议题",[topic]),("信息来源",["本单标题，尚未发送会议邀请。"])],"document")
        result=dict(summary=f"已按本单标题列出会议日期 {event} 与议题“{topic}”。")
    elif code=="S1":
        origin,refs=source(sources,packet.get("context_refs", ()))
        target=set(re.findall(r"(?:升级到|升级至|目标版本)\s*[:：]?\s*[vV]?(\d{1,3}(?:\.\d{1,3}){1,2})(?![\d.])",
                              packet["title"]))
        check(len(target)==1 and origin not in target)
        result=dict(summary="起始版本依据为"+"、".join(refs)+"。目标版本取自本单标题。",
                    version_from=origin,version_to=next(iter(target)))
    elif code=="Q1":
        origin,refs=source(sources)
        check(origin==deps["S1"]["result"]["version_from"] and not packet["title"])
        result=dict(summary="按原范围交叉核对 "+str(len(refs))+" 份来源，起始版本与依据表一致。")
    elif code=="S2":
        check(not sources and not packet["title"] and not deps)
        result=dict(summary="先核对适用范围与备份，再检查变更结果。列明回退条件、恢复验证和负责人。")
    elif code in ("S3","S4"):
        facts=deps["S1"]["result"]
        start,end=facts["version_from"],facts["version_to"]
        pair=f"{start} → {end}"
        edition="第 "+str(packet["generation"])+" 版"
        if code=="S3":
            check(deps["S2"]["result"]["summary"])
            refs=[f"{m['name']} v{m['version']} · {m['location']}" for m in facts["sources"]]
            check(refs)
            checks=packet.get("special_checks", [])
            if checks:
                refs=[f"M{i} {ref}" for i,ref in enumerate(refs,1)]
            context = packet.get("context_refs", ())
            primary = [ref for i,ref in enumerate(refs,1) if f"M{i}" not in context]
            check(primary)
            basis="起始版本依据为"+"、".join(primary)+"。目标版本以本单核对结论为准。"
            if context:
                basis+="仅作专项补充的资料为"+"、".join(refs[int(k[1:])-1] for k in context)+"。"
            out["checklist"]=document("升级前后检查表",pair+"    ·    "+edition,[
                ("实施前",[
                    basis,
                    f"现场负责人核对当前版本为 {start}，目标版本为 {end}。如不一致，停止并重新确认。",
                    "登记变更范围、窗口、审批人及值守联系人。确认回退预案已经复核。",
                    "记录备份编号、时间与保存位置。在隔离环境核实备份可恢复。"]),
                ("实施后拟检查",[
                    f"记录实际显示的版本，对照目标 {end}。核对关键服务、登录及主要流程。",
                    "按事先选定的样本核对变更前后数据，登记差异、耗时和处理人。"]),
                *([("客户专项核查",[item["line"] for item in checks])] if checks else []),
                ("结论与留证",[
                    "异常时暂停后续操作，按同版回退说明交负责人决定。未获确认前不宣布完成。",
                    "核对人 __________    时间 __________    证据位置 ____________________"])],"checklist")
            out["rollback"]=document("回退说明",f"计划版本 {pair}    ·    {edition}",[
                ("何时提请回退",[
                    f"如升级到 {end} 后关键流程不可用、核对数据不一致或超过批准窗口，暂停继续变更。",
                    "登记异常、影响范围和发现时间，交现场负责人决定。未获批准前不执行恢复。"]),
                ("回退前核对",[
                    basis,
                    f"确认目标环境与异常版本 {end} 一致，取出对应 {start} 的备份编号与验证记录。",
                    "先确认新增数据处理方案。备份缺失、验证失败或范围有疑问时，停止并升级处理。"]),
                ("恢复后的复核",[
                    f"由获准人员按现场已审批的恢复手册执行。复核版本 {start}、服务与关键流程。",
                    "对照检查表逐项复核数据。由负责人确认结果并留存时间、差异和证据。"])],"rollback")
            result=dict(summary=f"检查表与回退说明均采用 {pair}，已列出回退条件和核对项。")
            if checks:
                result["summary"]+=f"按本版计划列入 {len(checks)} 项客户专项核查。"
            if packet.get("repair_ids"):
                result["summary"]+="已重新编入退回项 "+"、".join(packet["repair_ids"])+"，待逐项复核。"
        else:
            out["reply_draft"]=document("客户回复草稿","尚未实施    ·    未对外发送",[
                ("拟沟通内容",[
                    f"您好，本次拟从 {start} 升级到 {end}。目前处于资料准备阶段，尚未实施。",
                    "计划在实施前核实备份与恢复条件，变更后复核关键流程和数据。"]),
                ("请协助确认",["请核对起始版本、可用窗口及现场联系人。收到确认后再协商实施安排。"])],"reply_draft")
            result=dict(summary="已保存客户回复草稿，明确尚未实施，没有对外发送。")
    elif code=="S5":
        context = packet.get("context_refs", ())
        start,refs=source(sources,context)
        check(packet["criteria"]==dict(A="版本与来源可追溯",B="检查表与回退说明一致",C="回复只保存为草稿，不外发"))
        docs={ref["kind"]:ref for k in ("S3","S4") for ref in deps[k]["files"]}
        check(set(docs)=={"checklist","rollback","reply_draft"})
        bodies={k:f["text"] for k,f in docs.items()}
        pair=re.search(r"(\d+(?:\.\d+)+)\s*→\s*(\d+(?:\.\d+)+)",bodies["checklist"])
        check(pair and pair[1]==start and pair[1]!=pair[2])
        end=pair[2]
        check(all(ref in bodies[k] for k in ("checklist","rollback") for ref in refs))
        if context:
            extra = [f"{alias} {m['name']} v{m['version']} · {m['location']}" for alias in context
                     for m in [sources[int(alias[1:])-1]]]
            check(all("仅作专项补充的资料为"+"、".join(extra)+"。" in bodies[k] for k in ("checklist","rollback")))
        check("草稿" in bodies["reply_draft"] and "尚未实施" in bodies["reply_draft"])
        checks=packet.get("special_checks", [])
        reviews,issues=special_review(docs["checklist"],checks) if checks else ([],[])
        problem=document_issue(docs,start,end,issues)
        refs_by_kind={k:v["sha256"][:12] for k,v in docs.items()}
        result=dict(summary="本次三份文档的版本、出处和草稿声明一致。",verdicts={
            "A":dict(passed=True,evidence=f"{refs[0]} 对应起始版本 {start}。"),
            "B":dict(passed=True,evidence=f"检查表 {refs_by_kind['checklist']} 和回退说明 {refs_by_kind['rollback']} 均为 {start} → {end}。"),
            "C":dict(passed=True,evidence=f"回复 {refs_by_kind['reply_draft']} 首段明确尚未实施，文件为草稿。")})
        if checks:
            result["special_review"]=reviews
            result["verdicts"]["B"]["evidence"]+=f"已核对 {len(checks)} 项客户专项要求。"
        if problem:
            key,issue=problem
            result["summary"]="复核未通过。请核对原文件的指定位置。"
            detail=issue["location"]+"，应为 "+issue["expected"]
            if issue["rule"].startswith("special_"):
                detail="；".join(v[1] for v in issues)[:750]+"。首项要求为 "+issue["expected"]
            result["verdicts"][key]=dict(passed=False,evidence=detail,issue=issue)
    elif code=="S6":
        check(not sources and not packet["title"])
        if "S5" in deps:
            checks=deps["S5"]["result"]["verdicts"]
            check(set(checks)==set(packet["criteria"]) and
                  all(v["passed"] is True and v["evidence"].strip() for v in checks.values()))
        else:
            check(deps["D1"]["result"]["summary"] and set(packet["criteria"])=={"A"})
        result=dict(summary="已完成本轮逐项核对，申请本人验收。")
    else:
        raise NeedsOwner()
    return dict(result=result,files=out)


if __name__=="__main__":
    try:
        data=work(json.loads(sys.stdin.buffer.read().decode("utf-8")))
        sys.stdout.buffer.write(json.dumps(data,ensure_ascii=False).encode("utf-8"))
    except NeedsOwner:
        sys.exit(65)
