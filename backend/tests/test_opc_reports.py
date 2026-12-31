"""中间件不产生正式交付。MCP 回执、文件与尝试一一对应。"""
from base64 import b64encode
from hashlib import sha256
from pathlib import Path
import pytest
from sqlalchemy import text

from task_center.core.errors import AppError
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_leases import change,claim,facts,stop
from test_opc_manual import docx
from test_opc_plans import reload_goal
from test_opc_protocol import KEY,deny,invoke,linked,reserved  # noqa: F401
from test_opc_schedule import turn

RESULTS={"S1":dict(summary="来源第1页",version_from="2.1",version_to="2.2"),
         "S2":dict(summary="列出检查项与回退要求"),"S3":dict(summary="已交表格和说明"),
         "S4":dict(summary="仅保留草稿"),"S5":dict(summary="逐项检查",
            verdicts={k:dict(passed=True,evidence="已核对文件 "+k) for k in "ABC"})}
CONTENT={"checklist":"升级前从 2.1 到 2.2 的检查表","rollback":"从 2.2 回退到 2.1 并验证",
         "reply_draft":"回复草稿，尚未实施。升级计划待确认。"}


def upload(c,a,kind,data=None,**extra):
    data=data if data is not None else docx(CONTENT[kind])
    return change(c,"put_opc_output",a,**{**dict(kind=kind,filename=kind+".docx",content=b64encode(data).decode(),
                  sha256=sha256(data).hexdigest()),**extra})


def send(c,a,files=None,**extra):
    code=a["step"]["code"]
    return change(c,"report_opc_step",a,**{**dict(result=RESULTS.get(code,{}),files=files or []),**extra})


def following(s,c):
    assert turn(s)==1
    m,=invoke(c,"list_opc_steps",device_key=KEY)["items"]
    return claim(c,m)


def receive(c,a,**kw):
    files=[upload(c,a,k)["file"] for k in a["step"]["outputs"] if k in CONTENT]
    out=send(c,a,files,**kw)
    return stop(c,a,outcome="completed",receipt_id=out["receipt"]["id"],files=files,
                inventory="registered" if files else "empty")


def test_first_five_report_separately_and_reviewer_only_has_current_step(linked):
    s=linked
    c,g,m=reserved(s)
    a=claim(c,m)
    for seq in range(1,6):
        code="S"+str(seq)
        assert a["step"]["code"]==code and a["epoch"]==seq
        if code=="S5":
            assert set(a["step"]["predecessors"])=={"S3","S4"}
            assert "会话" not in str(a["step"])
            assert {f["kind"] for v in a["step"]["predecessors"].values() for f in v["files"]}==set(CONTENT)
            assert "storage_key" not in str(a["step"]) and "credential" not in str(a["step"])
        files=[]
        for kind in a["step"]["outputs"]:
            if kind in CONTENT:
                raw=docx(CONTENT[kind])
                stored=upload(c,a,kind,raw,request_id="put-"+kind)
                assert upload(c,a,kind,raw,request_id="put-"+kind)==stored
                files.append(stored["file"])
        ack=send(c,a,files,request_id=code)
        assert ack["status"]=="reported" and ack["receipt"]["input_digest"]==a["binding"]["input_digest"]
        assert ack==send(c,a,files,request_id=code)
        assert ack["receipt"]==send(c,a,files,request_id=code+"-new")["receipt"]
        deny("IDEMPOTENCY_KEY_REUSED",send,c,a,files,request_id=code,result=dict(summary="不同"))
        deny("RESULT_CONFLICT",send,c,a,files,result=dict(summary="不同"))
        assert reload_goal(s,g)["task"]["status"]=="in_progress"
        assert facts(s)["active"]==1 and facts(s)["deliveries"]==0
        proof=stop(c,a,outcome="completed",receipt_id=ack["receipt"]["id"],files=files,
                   inventory="registered" if files else "empty")
        assert proof["stopped"] and facts(s)["active"]==0
        if seq<5:
            a=following(s,c)
    with s.factory() as db:
        for table,count in (("tasks",1),("files",3),("opc_outputs",3),("deliveries",0),("opc_attempts",5)):
            assert db.scalar(text(f"SELECT count(*) FROM {table}"))==count


def test_previous_role_missing_bad_and_cross_step_outputs_cannot_be_registered(linked):
    s=linked
    c,g,m=reserved(s)
    one=claim(c,m)
    deny("OUTPUT_CONFLICT",upload,c,one,"checklist")
    deny("VERSION_EVIDENCE",send,c,one,result=dict(summary="无依据",version_from="99.0",version_to="99.1"))
    receive(c,one)
    two=following(s,c)
    deny("LEASE_CONFLICT",send,c,one)
    deny("SKELETON_VERSION",send,c,two,result=dict(summary="引入 2.1"))
    receive(c,two)
    a=following(s,c)
    deny("STEP_FILE_MISSING",send,c,a)
    deny("FILE_REJECTED",upload,c,a,"checklist",b"wrong")
    deny("FILE_REJECTED",upload,c,a,"checklist",filename="../x.docx")
    deny("FILE_CHANGED",upload,c,a,"checklist",sha256="0"*64)
    deny("LEASE_CONFLICT",upload,c,a,"checklist",input_digest="0"*64)
    f=upload(c,a,"checklist")["file"]
    deny("OUTPUT_CONFLICT",upload,c,a,"checklist",data=docx("其他"))
    deny("STEP_FILE_MISSING",send,c,a,[f])
    k=upload(c,a,"rollback")["file"]
    deny("INVENTORY_REQUIRED",send,c,a,[f,{**k,"sha256":"0"*64}])
    deny("INVENTORY_REQUIRED",send,c,a,[f,{**k,"id":f["id"]}])
    with s.factory() as db:
        stored=db.scalar(text("SELECT storage_key FROM files WHERE id=:id"),dict(id=f["id"]))
    from task_center import files
    (files.DATA_DIR/"files"/stored).write_bytes(b"modified")
    deny("FILE_CHANGED",send,c,a,[f,k])
    assert facts(s)["deliveries"]==0 and facts(s)["active"]==1


def test_database_rejection_after_file_registration_rolls_back_physical_output(linked):
    from sqlalchemy.exc import IntegrityError
    from task_center import files
    s=linked
    c,g,m=reserved(s)
    receive(c,claim(c,m))
    receive(c,following(s,c))
    three=following(s,c)
    with s.factory() as db:
        db.execute(text("CREATE TRIGGER fail_output BEFORE INSERT ON opc_outputs "
                        "BEGIN SELECT RAISE(ABORT,'simulated error'); END"))
        db.commit()
    with pytest.raises((IntegrityError,AppError)):
        upload(c,three,"rollback",request_id="replay")
    assert not list((files.DATA_DIR/"files").iterdir())
    with s.factory() as db:
        assert not db.scalar(text("SELECT count(*) FROM files"))
        db.execute(text("DROP TRIGGER fail_output"))
        db.commit()
    assert upload(c,three,"rollback",request_id="replay")["file"]["kind"]=="rollback"
