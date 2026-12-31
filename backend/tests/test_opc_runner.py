"""独立进程跑真实资料技能，平台侧用真实分发和原主任务服务。"""
import asyncio
from copy import deepcopy
import json
from pathlib import Path

import pytest
from sqlalchemy import text

from task_center.agent_runner.runner import Runner,RunnerError,state_lock
from task_center.entrypoints.mcp.service import dispatch
from test_api import api_ctx  # noqa: F401
from test_opc_goals import solo  # noqa: F401
from test_opc_grants import configure
from test_opc_leases import facts
from test_opc_protocol import KEY,connection,linked  # noqa: F401
from test_opc_schedule import another,turn


class Platform:
    def __init__(self,c,root):
        self.c=c
        self.calls=[]
        self.root=root
        self.reply=None

    async def call(self,name,args):
        self.calls.append(name)
        if name=="report_opc_step":
            local=list(self.root.rglob(args["attempt_id"]+"/result.json"))
            assert len(local)==1 and json.loads(local[0].read_text())["result"]==args["result"]
        response=dispatch(self.c["token"],name,args)["data"]
        if self.reply:
            return self.reply(name,deepcopy(response))
        return response


def config(s,c,device_key=KEY):
    base=s.root/"runner"
    base.mkdir(exist_ok=True)
    hardware=base/"device-key"
    hardware.write_text(device_key)
    hardware.chmod(0o600)
    return dict(state_dir=str(base),device_key_file=str(hardware),client="codex",protocol="opc_step_v1",
                credential_id=c["id"],user_id="alice")


def tick(ctx,**opts):
    # 同步 Playwright 自带事件循环。阻塞等一次扫描完成，禁止嵌套运行或并发推进。
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as worker:
            return worker.submit(tick,ctx,**opts).result(timeout=80)
    cfg,client=ctx
    with state_lock(cfg["state_dir"]):
        r=Runner(cfg,client)
        return asyncio.run(r.scan(**opts))


def ready(s):
    c=connection(s)
    cfg=config(s,c)
    ctx=cfg,Platform(c,Path(cfg["state_dir"]))
    device=tick(ctx,allow_dispatch=False)
    assert device["state"]=="online"
    configure(s)
    return ctx,device["device_id"]


def order(s,device,name="甲",**changes):
    return another(s,name,devices=[device],**{**dict(title="客户"+name+"从 2.1 升级到 2.2，提供回退说明"),**changes})


def test_serial_role_isolation_office_files_and_no_team_submit(linked):
    s=linked
    ctx,d=ready(s)
    g=order(s,d)
    with s.factory() as db:
        before=db.execute(text("SELECT id,content,sha256 FROM opc_materials ORDER BY id")).all()
    sent=[]
    sessions=set()
    for index in range(1,6):
        assert turn(s)==1
        out=tick(ctx)
        assert out["state"]=="stopped" and out["code"]=="S"+str(index)
        assert facts(s)["active"]==facts(s)["deliveries"]==0
        assert out["receipt_id"] and out["stopped"] and out["exit_code"]==0
        assert out["session"] not in sessions
        sessions.add(out["session"])
        job=Runner(*ctx).state["opc"]
        folder=Runner(*ctx).root/job["directory"]
        assert job["binding"]["attempt_id"]==folder.name
        packet=json.loads((folder/"input.json").read_text())
        checkpoint=json.loads((folder/"result.json").read_text())
        assert checkpoint["files"]==job["local_files"] and checkpoint["session"]==out["session"]
        assert g["task"]["id"] in str(folder) and g["id"] in str(folder)
        assert "device_key" not in str(packet) and "lease_id" not in str(packet)
        assert all(ctx[1].c["token"] not in f.read_text() for f in folder.glob("*.json"))
        if index==2:
            assert "客户甲" not in str(packet)
        if index==3:
            from docx import Document
            for local in checkpoint["files"]:
                doc=Document(folder/"outputs"/local["filename"])
                assert any("登记表.txt v1 · 第一页" in p.text for p in doc.paragraphs)
        if index==4:
            assert "登记表.txt" not in str(packet) and "第一页" not in str(packet)
        if index==5:
            assert len(sent)==3 and len(packet["materials"])==1
            assert set(packet["predecessors"])=={"S3","S4"} and packet["fresh_session"]
            assert all(not dep["result"] for dep in packet["predecessors"].values())
            assert set(checkpoint["result"]["verdicts"])==set("ABC")
        sent.extend(job["remote_files"])
    assert all("opc" in name for name in ctx[1].calls)
    assert ctx[1].calls.count("report_opc_step")==5 and ctx[1].calls.count("stop_opc_step")==5
    assert "submit_result" not in ctx[1].calls
    with s.factory() as db:
        assert db.execute(text("SELECT id,content,sha256 FROM opc_materials ORDER BY id")).all()==before
        assert db.scalar(text("SELECT count(*) FROM tasks"))==1
        assert db.scalar(text("SELECT count(*) FROM files"))==3
        assert not db.scalar(text("SELECT count(*) FROM deliveries"))


def test_refuse_cross_goal_path_before_executing_and_no_legacy_fallthrough(linked):
    s=linked
    ctx,d=ready(s)
    g=order(s,d)
    assert turn(s)==1
    def crossed(name,body):
        if name=="claim_opc_step":
            body["step"]["directory"]="../other/outputs"
        return body
    ctx[1].reply=crossed
    with pytest.raises(RunnerError,match="OPC_DIRECTORY"):
        tick(ctx)
    assert not list(s.root.rglob("result.json"))
    assert "submit_result" not in ctx[1].calls and "report_opc_step" not in ctx[1].calls
    assert facts(s)["active"]==1
    with pytest.raises(RunnerError,match="OPC_STEP_ONLY"):
        asyncio.run(Runner(*ctx).finish(g["task"]["id"],"old",".","thread",{}))


def test_receipt_mismatch_keeps_lease_and_no_repeat_execution(linked):
    s=linked
    ctx,d=ready(s)
    order(s,d)
    assert turn(s)==1
    def mismatched(name,body):
        if name=="report_opc_step":
            body["receipt"]["input_digest"]="0"*64
        return body
    ctx[1].reply=mismatched
    with pytest.raises(RunnerError,match="OPC_RECEIPT"):
        tick(ctx)
    assert facts(s)["active"]==1 and facts(s)["deliveries"]==0
    assert ctx[1].calls.count("stop_opc_step")==0 and len(list(s.root.rglob("result.json")))==1
    assert turn(s)==0


def test_approved_switch_keeps_prior_customer_out_of_new_context(linked):
    from test_opc_manual import operate
    s=linked
    ctx,d=ready(s)
    a=order(s,d,"华西甲",due_at="2037-01-01T09:00:00+08:00")
    b=order(s,d,"金牛乙",due_at="2037-01-08T09:00:00+08:00")
    assert turn(s)==1
    first=tick(ctx)
    prior=Runner(*ctx)
    old=prior.root/prior.state["opc"]["directory"]
    original=(old/"input.json").read_bytes()
    operate(s,b,"pin",pinned=True)
    assert turn(s)==1
    second=tick(ctx)
    current=Runner(*ctx)
    recent=current.root/current.state["opc"]["directory"]
    assert a["id"] in str(old) and b["id"] in str(recent) and first["session"]!=second["session"]
    assert original==(old/"input.json").read_bytes()
    assert first["code"]==second["code"]=="S1"
    for f in recent.glob("*.json"):
        content=f.read_text()
        assert all(v not in content for v in ("华西甲",a["id"],a["materials"][0]["id"],first["session"]))
    assert "金牛乙" in (recent/"input.json").read_text()


@pytest.mark.parametrize("wrong",["missing","symlink","extra","source","hardlink"])
def test_artifact_is_bound_to_fresh_workspace_before_upload(linked,monkeypatch,wrong):
    from task_center.agent_runner.opc_steps import Steps
    s=linked
    ctx,d=ready(s)
    order(s,d)
    for _ in range(2):
        assert turn(s)==1 and tick(ctx)["state"]=="stopped"
    original=Steps.publish
    async def injected(self):
        path=self.workspace()
        files=path/"outputs"
        target=files/"rollback.docx"
        alternate=s.root/"external.docx"
        alternate.write_bytes(target.read_bytes())
        if wrong=="source":
            p=path/"input.json"
            p.chmod(0o600)
            data=json.loads(p.read_text())
            data["title"]="替换过的内容"
            p.write_text(json.dumps(data))
        elif wrong=="extra":
            (files/"unlisted.docx").write_bytes(alternate.read_bytes())
        else:
            target.unlink()
            if wrong=="symlink":
                target.symlink_to(alternate)
            elif wrong=="hardlink":
                target.hardlink_to(alternate)
        return await original(self)
    monkeypatch.setattr(Steps,"publish",injected)
    assert turn(s)==1
    with pytest.raises(RunnerError,match="OPC_(FILE|SOURCE)"):
        tick(ctx)
    assert ctx[1].calls.count("put_opc_output")==0 and facts(s)["active"]==1


def test_cli_status_and_doctor_never_contact_remote_or_print_key(linked):
    import subprocess,sys
    s=linked
    c=connection(s)
    cfg=config(s,c)
    folder=Path(cfg["state_dir"])
    token=folder/"key"
    token.write_text(c["token"])
    token.chmod(0o600)
    cfg.update(mcp_url="http://127.0.0.1:1/mcp",token_file=str(token),controller_directory=str(folder))
    path=folder/"config.json"
    path.write_text(json.dumps(cfg))
    script=Path(__file__).resolve().parents[2]/"scripts"/"codex_runner.py"
    for action,code in (("doctor",0),("status",0),("inspect",1)):
        proc=subprocess.run([sys.executable,str(script),"--config",str(path),action],
                cwd=folder,capture_output=True,text=True,timeout=15)
        assert proc.returncode==code and KEY not in proc.stdout and c["token"] not in proc.stdout
        data=json.loads(proc.stdout)
        if code:
            assert data["code"]=="OPC_STEP_ONLY"
        else:
            assert data["protocol"]=="opc_step_v1"
    assert not (folder/"state.json").exists() and not (folder/"last-scan.json").exists()


def test_missing_target_requires_owner_and_does_not_fabricate_progress(linked):
    s=linked
    ctx,d=ready(s)
    order(s,d,title="客户甲升级检查，尚未提供目标版本")
    assert turn(s)==1
    result=tick(ctx)
    assert result["state"]=="failed" and result["exit_code"]==65 and result["stopped"]
    assert not facts(s)["active"] and "report_opc_step" not in ctx[1].calls
    assert turn(s)==0 and not facts(s)["deliveries"]



@pytest.mark.parametrize("field,bad",[
    ("tools",["read_source","send"]),("outputs",["version_evidence","unapproved"]),
    ("forbidden",[]),("skill_version",True),("check","skip"),("predecessors",{"S0":{"result":{}}})])
def test_unexpected_skill_scope_stops_before_any_job_access(linked,field,bad):
    s=linked
    ctx,d=ready(s)
    order(s,d)
    assert turn(s)==1
    def changed(name,body):
        if name=="claim_opc_step":
            body["step"][field]=bad
        return body
    ctx[1].reply=changed
    with pytest.raises(RunnerError,match="OPC_SKILL"):
        tick(ctx)
    assert not list(s.root.rglob("input.json")) and "report_opc_step" not in ctx[1].calls


def test_simple_meeting_never_invents_a_date_or_topic(linked):
    s=linked
    ctx,d=ready(s)
    another(s,"简",devices=[d],sources=False,title="整理会议目录，2027年1月5日，议题 服务计划",
            criteria=["列出会议议题和日期"])
    assert turn(s)==1
    result=tick(ctx)
    assert result["code"]=="D1" and result["state"]=="stopped"
    assert [r["kind"] for r in Runner(*ctx).state["opc"]["remote_files"]]==["document"]
    from task_center.agent_runner.opc_document import work,NeedsOwner
    packet=json.loads(next(s.root.rglob("input.json")).read_text())
    for bad in ("整理会议目录","整理会议目录，2027年2月30日，议题 服务计划"):
        with pytest.raises(NeedsOwner):
            work(dict(packet,title=bad))


def test_conflicting_start_versions_in_one_source():
    from task_center.agent_runner.opc_document import source,NeedsOwner
    with pytest.raises(NeedsOwner):
        source([dict(name="来源",location="摘要",version=1,text="起始版本 2.1，当前版本 2.0")])
