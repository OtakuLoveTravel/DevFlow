"""个人执行端。绝不枚举普通任务，持有外层 Runner 文件锁时每次只接一份预约。"""
import asyncio
from base64 import b64decode,b64encode
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from time import monotonic
from uuid import uuid4

from .portable import NO_WINDOW,private_key_file
from .runner import RunnerError,atomic_json


PROTOCOL="opc_step_v1"
VERSION="1.0.0"
ID=re.compile("[0-9a-f]{32}")
FILES={"S3":["checklist","rollback"],"S4":["reply_draft"],"D1":["document"]}
SKILLS={"D1":("writer","opc.documents"),"S1":("checker","opc.sources"),"Q1":("checker","opc.sources"),"S2":("writer","opc.documents"),"S3":("writer","opc.documents"),
        "S4":("writer","opc.documents"),"S5":("reviewer","opc.review"),"S6":("manager","opc.coordinate")}
TOOLS={"manager":["propose","summarize"],"checker":["read_source","cite"],
       "writer":["read_input","write_output"],"reviewer":["read_input","compare"]}
REQUIRED={"D1":("check_document",["document"],[set()]),"S1":("cite_version",["version_evidence"],[set()]),
          "Q1":("cross_check",["source_check"],[{"S1"}]),
          "S2":("no_customer_version",["skeleton"],[set()]),"S3":("matching_versions",FILES["S3"],[{"S1","S2"}]),
          "S4":("draft_only",FILES["S4"],[{"S1"}]),"S5":("review_all",["verification"],[{"S3","S4"}]),
          "S6":("all_evidence",["manifest"],[{"S5"},{"D1"}])}
FORBIDDEN=["send","overwrite_sources","business_write","final_accept","payment","external_commitment"]
MAX_OUTPUT=3*1024*1024


def expect(test,code):
    if not test:
        raise RunnerError(code)


def new():
    return uuid4().hex


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    data=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
    return sha256(data).hexdigest()


def folder(root,*names,create=True):
    for part in names:
        expect(re.fullmatch("[a-z0-9-]+",part),"OPC_DIRECTORY")
        root=root/part
        if create:
            root.mkdir(mode=0o700,exist_ok=True)
        expect(root.is_dir() and not root.is_symlink() and not root.is_junction() and root.resolve()==root,
               "OPC_DIRECTORY")
    return root


def personal_root(base,cfg):
    key=cfg.get("credential_id","")
    expect(cfg.get("client")=="codex" and re.fullmatch("opc-[0-9a-f]{32}",key),"OPC_CONNECTION")
    base.mkdir(mode=0o700,parents=True,exist_ok=True)
    root=folder(base,"opc-v1",key)
    for file in ("state.json","state.tmp"):
        p=root/file
        expect(not p.is_symlink() and (not p.exists() or p.is_file() and p.stat().st_nlink==1),"OPC_DIRECTORY")
    return root


def save_once(path,raw):
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(0o400 if os.name!="nt" else 0o600)


def safe_read(path,limit=MAX_OUTPUT):
    expect(path.is_file() and not path.is_symlink(),"OPC_FILE")
    fd=os.open(path,os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0))
    with os.fdopen(fd,"rb") as stream:
        st=os.fstat(fd)
        expect(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and 0<st.st_size<=limit,"OPC_FILE")
        data=stream.read(limit+1)
        expect(len(data)==st.st_size,"OPC_FILE")
    return data


def run_process(path,packet):
    """固定的本机技能。只从 stdin 收本步数据，不传授权上下文、对话历史或主机环境。"""
    worker=Path(__file__).with_name("opc_document.py").resolve()
    env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","LANG") if k in os.environ}
    env.update(HOME=str(path),TMPDIR=str(path),TEMP=str(path),TMP=str(path))
    started=stamp()
    tick=monotonic()
    proc=subprocess.Popen([sys.executable,"-I","-B",str(worker)],cwd=path,env=env,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
    try:
        body,_=proc.communicate(input=json.dumps(packet,ensure_ascii=False).encode("utf-8"),
                                timeout=min(60,packet["timeout"]*60))
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        body=b""
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    evidence=dict(pid=proc.pid,started_at=started,ended_at=stamp(),exit_code=proc.returncode,
                  elapsed_ms=round((monotonic()-tick)*1000),stopped=proc.poll() is not None)
    return evidence,json.loads(body) if not proc.returncode else None


def validate(meta,claim):
    packet=claim["step"]
    binding=claim["binding"]
    code=meta["code"]
    expect(packet.get("protocol")==PROTOCOL and packet["fresh_session"] is True
           and packet["code"]==code and packet["goal_id"]==meta["goal_id"]
           and all(packet[k]==binding[k] for k in ("attempt_id","generation","input_digest"))
           and all(binding[k]==meta[k] for k in ("reservation_id","input_digest","grant_version","plan_version")),
           "OPC_BINDING")
    expect(SKILLS.get(code)==(packet["role"],packet["skill"]) and type(packet["skill_version"]) is int
           and packet["skill_version"]==1 and packet["tools"]==TOOLS[packet["role"]]
           and packet["forbidden"]==FORBIDDEN and type(packet["timeout"]) is int and 1<=packet["timeout"]<=30,
           "OPC_SKILL")
    check,outputs,dependencies=REQUIRED[code]
    expect(packet["outputs"]==outputs and packet["check"]==check
           and set(packet["predecessors"]) in dependencies
           and bool(packet["materials"])==(code in ("S1","Q1","S5"))
           and bool(packet["title"])==(code in ("S1","D1")),"OPC_SKILL")
    for field in ("task_id","goal_id","attempt_id"):
        expect(ID.fullmatch(packet[field]),"OPC_DIRECTORY")
    expect(type(packet["round"]) is int and packet["round"]>0,"OPC_DIRECTORY")
    expected="opc/{goal_id}/{round}/{attempt_id}/outputs".format(**packet)
    expect(packet["directory"]==expected,"OPC_DIRECTORY")
    if "context_refs" in packet:
        refs = packet["context_refs"]
        expect(code in ("S1","S3","S5") and isinstance(refs,list) and refs,"OPC_SKILL")
        sources = packet["predecessors"]["S1"]["result"]["sources"] if code=="S3" else packet["materials"]
        expect(len(refs)<len(sources) and refs==[
            f"M{i}" for i in range(1,len(sources)+1) if f"M{i}" in refs],"OPC_SKILL")
    if "special_checks" in packet:
        checks=packet["special_checks"]
        expect(code in ("S3","S5") and isinstance(checks,list) and 1<=len(checks)<=20,"OPC_SKILL")
        for index,item in enumerate(checks,1):
            expect(isinstance(item,dict) and set(item)=={"id","subject","action","sources","line"}
                   and item["id"]==f"Z{index:02}" and isinstance(item["line"],str)
                   and item["line"].startswith(item["id"]+" ｜ ") and len(item["line"])<=300
                   and "\n" not in item["line"] and "\r" not in item["line"],"OPC_SKILL")
    if "repair_ids" in packet:
        ids=packet["repair_ids"]
        expect(code=="S3" and packet["generation"]>1 and isinstance(ids,list) and ids
               and ids==[item["id"] for item in packet.get("special_checks",[]) if item["id"] in ids],"OPC_SKILL")
    for source in packet["materials"]:
        expect(source["sha256"]==sha256(source["text"].encode("utf-8")).hexdigest(),"OPC_SOURCE")
    return packet


class Steps:
    def __init__(self,runner):
        self.runner=runner
        self.platform=runner.platform
        self.root=runner.root
        self.state=runner.state
        self.job=self.state.get("opc")
        cfg=runner.config
        key=Path(cfg["device_key_file"])
        expect(not key.is_symlink() and private_key_file(key),"OPC_DEVICE_KEY")
        self.device=safe_read(key,256).decode("utf-8").strip()
        expect(re.fullmatch("[a-zA-Z0-9_-]{32,128}",self.device),"OPC_DEVICE_KEY")

    def save(self,**updates):
        self.job.update(updates,updated_at=stamp())
        self.state["opc"]=self.job
        self.runner.save()

    async def call(self,name,**fields):
        return await self.platform.call(name,dict(**fields,device_key=self.device))

    async def beat(self):
        cfg=self.runner.config
        probe=self.root/("probe-"+new())
        try:
            with probe.open("xb") as stream:
                stream.write(b"1")
            probe.unlink()
            ready=True
        except OSError:
            ready=False
        device=await self.call("opc_device_heartbeat",client="codex",version=VERSION,protocol=PROTOCOL,
                               request_id=new(),enabled=not self.runner.paused(),workspace_ready=ready,
                               source_check_v1=True,special_checks_v1=True,context_refs_v1=True)
        expect(device.get("protocol")==PROTOCOL and device["connection_id"]==cfg["credential_id"]
               and device["user_id"]==cfg["user_id"],"OPC_CONNECTION")
        expect(ready,"OPC_WORKSPACE")
        return device

    async def scan(self,*,allow_dispatch=True):
        device=await self.beat()
        active=self.job and self.job["state"] not in ("stopped","failed","held_result")
        if allow_dispatch and active and self.job["state"]=="confirming_empty":
            expect(self.job["device_id"]==device["id"],"OPC_CONNECTION")
            return await self.confirm_empty()
        if allow_dispatch and active and self.job["state"]!="claiming":
            from .opc_recovery import reconcile
            result=await reconcile(self,device)
            return dict(**result,reconciled=True)
        if not device["enabled"] or not allow_dispatch or device["dispatch_disabled"]:
            return dict(state="online" if device["enabled"] else "paused",device_id=device["id"],
                        disabled=device["dispatch_disabled"])
        if active:
            expect(self.job["device_id"]==device["id"],"OPC_CONNECTION")
            return await self.start()  # 尚未收到领取回执，原号重放，不创建下一份尝试。
        items=(await self.call("list_opc_steps"))["items"]
        if not items:
            return dict(state="idle")
        expect(len(items)==1,"OPC_CAPACITY")
        meta=items[0]
        self.job=dict(protocol=PROTOCOL,session=new(),meta=meta,claim_id=new(),code=meta["code"],device_id=device["id"])
        self.save(state="claiming")
        return await self.start()

    async def start(self):
        job=self.job
        args={k:v for k,v in job["meta"].items() if k not in ("goal_id","code")}
        claimed=await self.call("claim_opc_step",request_id=job["claim_id"],**args)
        if claimed.get("stop_only"):
            binding=claimed["binding"]
            expect(job["state"]=="claiming" and "step" not in claimed and claimed["goal_id"]==job["meta"]["goal_id"]
                   and all(binding[k]==job["meta"][k] for k in ("reservation_id","input_digest","plan_version","grant_version"))
                   and ID.fullmatch(binding["attempt_id"]) and ID.fullmatch(claimed["task_id"])
                   and type(claimed["round"]) is int and claimed["round"]>0,"OPC_BINDING")
            self.save(state="confirming_empty",task_id=claimed["task_id"],round=claimed["round"],
                      binding=binding,epoch=claimed["epoch"],request_ids={})
            return await self.confirm_empty()
        packet=validate(job["meta"],claimed)
        path=folder(self.root,packet["task_id"],"opc",packet["goal_id"],str(packet["round"]),packet["attempt_id"])
        expect(not list(path.iterdir()),"OPC_DIRECTORY")
        folder(path,"outputs")
        save_once(path/"input.json",json.dumps(packet,ensure_ascii=False).encode("utf-8"))
        self.save(state="claimed",task_id=packet["task_id"],directory=path.relative_to(self.root).as_posix(),
                  binding=claimed["binding"],epoch=claimed["epoch"],expires_at=claimed["expires_at"],
                  packet_digest=digest(packet),remote_files=[],local_files=[],request_ids={})
        return await self.work(path,packet)

    async def confirm_empty(self):
        # 从未写过 claimed 状态。若原尝试目录已存在或路径异常，保留原端保护。
        job=self.job
        path=self.root
        for part in (job["task_id"],"opc",job["meta"]["goal_id"],str(job["round"]),job["binding"]["attempt_id"]):
            expect(re.fullmatch("[a-z0-9-]+",part),"OPC_DIRECTORY")
            path=path/part
            expect(not path.is_symlink() and not path.is_junction() and path.resolve()==path,"OPC_DIRECTORY")
        expect(not path.exists(),"OPC_STOP_UNKNOWN")
        reply=await self.write("stop_empty","stop_opc_step",outcome="interrupted",stopped=True,
                               never_started=True,files=[],inventory="empty")
        expect(reply["stopped"] and reply["never_started"] and reply["attempt_id"]==job["binding"]["attempt_id"]
               and reply["epoch"]==job["epoch"] and reply["status"]=="failed" and not reply["registered"]
               and reply["outcome"]=="interrupted" and not reply["retry_at"],"OPC_RECEIPT")
        self.save(intent=None,stop=reply,state="failed")
        return dict(state="failed",code=job["code"],stopped=True,never_started=True)

    def workspace(self):
        job=self.job
        parts=[job["task_id"],"opc",job["meta"]["goal_id"]]
        segments=job["directory"].split("/")
        expect(len(segments)==5 and segments[:3]==parts and segments[-1]==job["binding"]["attempt_id"]
               and segments[3].isdigit(),"OPC_DIRECTORY")
        path=folder(self.root,*segments,create=False)
        folder(path,"outputs",create=False)
        packet=json.loads(safe_read(path/"input.json",20*1024*1024))
        expect(digest(packet)==job["packet_digest"] and packet["attempt_id"]==segments[-1]
               and packet["input_digest"]==job["binding"]["input_digest"] and str(packet["round"])==segments[3],
               "OPC_SOURCE")
        return path

    async def work(self,path,packet):
        self.save(state="executing")
        evidence,product=await asyncio.to_thread(run_process,path,packet)
        expect(evidence["stopped"],"OPC_STOP_UNKNOWN")
        self.save(process=evidence,state="process_stopped")
        if evidence["exit_code"]:
            reason={75:"transient",77:"permission"}.get(evidence["exit_code"],"failed")
            return await self.stop(reason)
        expected=FILES.get(packet["code"],[])
        expect(set(product["files"])==set(expected),"OPC_FILES")
        local=[]
        for kind in expected:
            data=b64decode(product["files"][kind],validate=True)
            expect(0<len(data)<=MAX_OUTPUT,"OPC_FILE")
            filename=kind+".docx"
            save_once(path/"outputs"/filename,data)
            local.append(dict(filename=filename,kind=kind,sha256=sha256(data).hexdigest()))
        checkpoint=dict(session=self.job["session"],attempt_id=packet["attempt_id"],files=local,
                        result=product["result"],input_digest=packet["input_digest"],process=evidence)
        # 先保存预期摘要。若在原子替换后断电，重启仍可核验同一结果，无需重跑技能。
        self.save(state="saving",local_files=local,result_digest=digest(checkpoint))
        atomic_json(path/"result.json",checkpoint)
        self.save(state="saved",saved_at=stamp())
        return await self.publish()

    def verify_local(self):
        path=self.workspace()
        job=self.job
        record=json.loads(safe_read(path/"result.json"))
        expect(digest(record)==job["result_digest"] and record["session"]==job["session"]
               and record["attempt_id"]==job["binding"]["attempt_id"] and record["files"]==job["local_files"]
               and record["input_digest"]==job["binding"]["input_digest"]
               and record["process"]==job["process"] and job["process"]["stopped"],"OPC_CHECKPOINT")
        names={item.name for item in (path/"outputs").iterdir()}
        expect(names=={k+".docx" for k in FILES.get(job["code"],())},"OPC_FILES")
        for ref in record["files"]:
            expect(ref["filename"] in names and ref["filename"]==ref["kind"]+".docx","OPC_FILES")
            expect(sha256(safe_read(path/"outputs"/ref["filename"])).hexdigest()==ref["sha256"],"OPC_FILE")
        return record

    async def write(self,operation,tool,**fields):
        job=self.job
        key=job["request_ids"].setdefault(operation,new())
        self.save(intent=operation)
        return await self.call(tool,**job["binding"],request_id=key,**fields)

    async def publish(self):
        record=self.verify_local()
        job=self.job
        if not job.get("checkpoint"):
            from .opc_recovery import local_proof,verify_proof
            proof=local_proof(self,record)
            reply=await self.write("checkpoint","record_opc_checkpoint",**proof)
            expect(reply["binding"]==job["binding"],"OPC_RECEIPT")
            verify_proof(reply["checkpoint"],proof)
            self.save(checkpoint=reply["checkpoint"],intent=None)
        for ref in job["local_files"]:
            if any(r["kind"]==ref["kind"] and r["sha256"]==ref["sha256"] for r in job["remote_files"]):
                continue
            raw=safe_read(self.workspace()/"outputs"/ref["filename"])
            expect(sha256(raw).hexdigest()==ref["sha256"],"OPC_FILE")
            response=await self.write(ref["kind"],"put_opc_output",**ref,content=b64encode(raw).decode("ascii"))
            remote=response["file"]
            expect(response["binding"]==job["binding"] and remote["id"] and
                   all(remote[k]==ref[k] for k in ("kind","sha256")),"OPC_RECEIPT")
            self.save(remote_files=[*job["remote_files"],remote],intent=None,state="uploading")
        self.verify_local()
        response=await self.write("report","report_opc_step",files=job["remote_files"],result=record["result"])
        self.accept_receipt(response,record)
        return await self.stop("completed")

    def accept_receipt(self,response,record):
        job=self.job
        ack=response["receipt"]
        expect(response["status"]=="reported" and response["binding"]==job["binding"]
               and ack["id"] and ack["epoch"]==job["epoch"] and ack["code"]==job["code"]
               and all(ack[k]==job["binding"][k] for k in ("generation","input_digest","attempt_id"))
               and ack["payload_digest"]==digest(record["result"])
               and ack["files"]==sorted(job["remote_files"],key=lambda r:r["kind"]),"OPC_RECEIPT")
        self.save(receipt=ack,intent=None,state="reported")

    async def stop(self,outcome,*,preserve=False):
        job=self.job
        path=self.workspace()
        if "result_digest" in job:
            self.verify_local()
        else:
            expect(not list((path/"outputs").iterdir()) and not (path/"result.json").exists(),"OPC_FILES")
        partial=len(job["remote_files"])!=len(job["local_files"])
        expect(job["process"]["stopped"] and (not partial or preserve and outcome=="interrupted"
               and job.get("checkpoint")),"OPC_STOP_UNKNOWN")
        extras={"receipt_id":job["receipt"]["id"]} if job.get("receipt") else {}
        if partial:
            extras["checkpoint_id"]=job["checkpoint"]["id"]
        reply=await self.write("stop_"+outcome,"stop_opc_step",outcome=outcome,stopped=True,files=job["remote_files"],
                        inventory="registered" if job["remote_files"] else "empty",**extras)
        return self.close(reply,outcome)

    def close(self,reply,outcome):
        job=self.job
        path=self.workspace()
        status="stopped" if outcome=="completed" else "held_result" if job.get("receipt") else "failed"
        missing=sorted({f["kind"] for f in job["local_files"]}-{f["kind"] for f in job["remote_files"]})
        expect(reply.get("local_only",[])==missing and (not missing or outcome=="interrupted"
               and job.get("checkpoint") and reply.get("checkpoint_id")==job["checkpoint"]["id"]),"OPC_RECEIPT")
        expect(reply["stopped"] and reply["attempt_id"]==job["binding"]["attempt_id"]
               and reply["epoch"]==job["epoch"] and reply["registered"]==len(job["remote_files"])
               and reply["outcome"]==outcome and reply["status"]==status,"OPC_RECEIPT")
        delivery=reply.get("delivery")
        if job["code"]=="S6" and outcome=="completed":
            packet=json.loads(safe_read(path/"input.json"))
            expect(delivery and ID.fullmatch(delivery["id"]) and delivery["version"]==delivery["round"]==packet["round"]
                   and delivery["status"]=="pending_review" and re.fullmatch("[0-9a-f]{64}",delivery["fingerprint"]),
                   "OPC_RECEIPT")
        else:
            expect(not delivery,"OPC_RECEIPT")
        atomic_json(path/"receipt.json",dict(receipt=job.get("receipt"),stop=reply))
        self.save(intent=None,stop=reply,state=reply["status"],pause_reason=None)
        return dict(state=job["state"],code=job["code"],session=job["session"],epoch=job["epoch"],
                    stopped=reply["stopped"],receipt_id=(job.get("receipt") or {}).get("id"),exit_code=job["process"]["exit_code"],
                    retry_at=reply["retry_at"],delivery=delivery)


async def command(name,config):
    """一次性前台命令，沿用外层批准的配置、令牌文件权限检查和排他锁。"""
    from importlib.util import find_spec
    from .client import connect
    from .runner import Runner
    expect(name in ("doctor","status","scan","probe"),"OPC_STEP_ONLY")
    expect(not config.get("account_name") and not config.get("worker_handoff"),"OPC_CONNECTION")
    runner=Runner(config,None)
    if name=="status":
        job=runner.state.get("opc",{})
        return dict(protocol=PROTOCOL,paused=runner.paused(),local=bool(job.get("saved_at")),
                    received=(job.get("receipt") or {}).get("id"),delivery=(job.get("stop") or {}).get("delivery"),
                    registered=len(job.get("remote_files",[])),**{k:job[k] for k in
                    ("code","epoch","state","session","updated_at","pause_reason") if k in job})
    expect(sys.version_info>=(3,12) and find_spec("docx") is not None,"OPC_DOCUMENT_RUNTIME")
    expect(not Path(config["token_file"]).is_symlink(),"KEY_PERMISSIONS")
    Steps(runner)
    if name=="doctor":
        return dict(ok=True,protocol=PROTOCOL,version=VERSION,provider="local_document")
    if name=="scan":
        expect(Path.cwd().resolve()==Path(config["controller_directory"]).resolve(),"CONTROLLER_PROJECT_MISMATCH")
    token=Path(config["token_file"]).read_text(encoding="utf-8-sig").strip()
    async with connect(config["mcp_url"],token) as platform:
        runner.platform=platform
        return await runner.scan(allow_dispatch=name=="scan")
