"""仅供隔离验收。使用发布包中的前台 Runner 与经授权的本机回环 MCP，绝不加载本机订阅配置。"""
from collections import Counter
from contextlib import asynccontextmanager,contextmanager
from datetime import datetime,timezone
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
from threading import Thread
from time import monotonic,sleep
from uuid import uuid4
from zipfile import ZipFile

from fastapi import FastAPI
from sqlalchemy import text
import uvicorn

from task_center.agent_subscription import bundle_bytes
from task_center.agent_runner.opc_steps import VERSION,PROTOCOL
from task_center.entrypoints.mcp.server import create_mcp_app
from task_center.opc import events
from test_opc_protocol import connection
from test_opc_grants import configure
from test_opc_manual import operate
from test_opc_plans import save_plan,reload_goal

ROOT=Path(__file__).resolve().parents[2]


def stamp():
    return datetime.now(timezone.utc).isoformat()


def versions():
    base=ROOT/"backend"/"src"/"task_center"
    paths=[*base.glob("opc/*.py"),*base.glob("agent_runner/*.py"),*base.glob("entrypoints/mcp/*.py"),
           base/"services.py",base/"files.py",base/"devices.py",base/"agent_subscription.py",ROOT/"scripts/codex_runner.py"]
    sha=sha256()
    for p in sorted(paths):
        sha.update(p.relative_to(ROOT).as_posix().encode()+b"\x00"+sha256(p.read_bytes()).digest())
    return dict(os=platform.system(),system=platform.mac_ver()[0] or platform.release(),arch=platform.machine(),
                python=platform.python_version(),runner=VERSION,protocol=PROTOCOL,mcp=version("mcp"),
                service="1.0.0",uvicorn=version("uvicorn"),fastapi=version("fastapi"),source=sha.hexdigest(),
                base=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())


class Wire:
    """只记录操作名和时刻。在平台实际成功后截断对应 HTTP 响应，迫使原端按检查点恢复。"""
    def __init__(self,app):
        self.app=app
        self.drop=[]
        self.cuts=[]
        self.calls=Counter()

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope["method"]!="POST":
            return await self.app(scope,receive,send)
        operation=""
        chunks=[]
        async def incoming():
            nonlocal operation
            msg=await receive()
            if msg["type"]=="http.request":
                chunks.append(msg.get("body",b""))
                if not msg.get("more_body"):
                    rpc=json.loads(b"".join(chunks))
                    if rpc.get("method")=="tools/call":
                        operation=rpc["params"]["name"]
                        self.calls[operation]+=1
            return msg
        async def outgoing(msg):
            if msg["type"]=="http.response.body" and self.drop and self.drop[0]==operation:
                payload=json.loads(msg["body"])
                result=payload.get("result",{}).get("structuredContent",{})
                data=result.get("data",{})
                if result.get("ok") and (operation!="stop_opc_step" or data.get("delivery")):
                    self.drop.pop(0)
                    self.cuts.append(dict(at=stamp(),operation=operation,committed=True))
                    # 已发送头部。只发少量内容并中断 ASGI 应答，Uvicorn 关闭本次本机 TCP 连接。
                    await send(dict(type="http.response.body",body=msg["body"][:5],more_body=True))
                    raise ConnectionAbortedError("isolated MCP response cut")
            await send(msg)
        await self.app(scope,incoming,outgoing)


@contextmanager
def loopback():
    service=create_mcp_app()

    @asynccontextmanager
    async def lifespan(app):
        async with service.session_manager.run():
            yield
    app=FastAPI(lifespan=lifespan)
    app.mount("/mcp",service)
    wire=Wire(app)
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1",0))
        url=f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        cfg=uvicorn.Config(wire,host="127.0.0.1",lifespan="on",http="h11",ws="none",
                           access_log=False,log_level="critical",log_config=None)
        server=uvicorn.Server(cfg)
        thread=Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            end=monotonic()+10
            while not server.started and thread.is_alive() and monotonic()<end:
                sleep(.02)
            assert server.started
            yield url,wire
        finally:
            server.should_exit=True
            thread.join(timeout=12)
            assert not thread.is_alive()


def private(p,value):
    with p.open("x",encoding="utf-8") as f:
        p.chmod(0o600)
        f.write(value)


def unpack(root):
    # 只解包本次构建的 Python 运行时。不安装订阅、注册调度或触碰已有目录。
    with ZipFile(BytesIO(bundle_bytes())) as z:
        for item in z.namelist():
            if item.startswith("devflow-subscription/runtime/") and item.endswith(".py"):
                p=root/item.removeprefix("devflow-subscription/runtime/")
                assert p.resolve().is_relative_to(root.resolve())
                p.parent.mkdir(0o700,parents=True,exist_ok=True)
                p.write_bytes(z.read(item))
                assert p.read_bytes()==(ROOT/p.relative_to(root)).read_bytes()
    (root/"backend/src/task_center/__init__.py").touch()
    return root/"scripts"/"codex_runner.py"


class Host:
    def __init__(self,s,url,wire):
        self.s,self.url,self.wire=s,url,wire
        self.root=s.root/"local-pilot"
        self.root.mkdir(0o700)
        self.cli=unpack(self.root/"bundle")
        self.identity=connection(s)
        self.key=self.root/"access"
        self.device=self.root/"device-id"
        self.cfg=self.root/"runner.json"
        self.state=self.root/"work"
        self.dir=self.state/"opc-v1"/self.identity["id"]
        self.log=[]
        self.timeline=[]
        private(self.key,self.identity["token"])
        private(self.device,uuid4().hex)
        private(self.cfg,json.dumps(dict(protocol=PROTOCOL,client="codex",max_parallel_tasks=1,
            state_dir=str(self.state),device_key_file=str(self.device),token_file=str(self.key),
            user_id="alice",credential_id=self.identity["id"],mcp_url=url,controller_directory=str(self.root))))

    def close(self):
        self.key.unlink(missing_ok=True)
        self.device.unlink(missing_ok=True)

    def run(self,action,*,cut=False,fail_worker=False):
        cli=self.cli
        if fail_worker:
            # 仅在隔离测试副本里把本步工作进程替换为退出 75 的故障桩。Runner、时钟和服务均原样运行。
            copy=self.root/"simulated-transient"
            cli=copy/"scripts"/"codex_runner.py"
            if not cli.exists():
                unpack(copy)
                (copy/"backend/src/task_center/agent_runner/opc_document.py").write_text(
                    "import sys\nsys.stdin.buffer.read()\nsys.exit(75)\n")
        env=dict(PATH=os.environ.get("PATH",""),LANG="en_US.UTF-8",PYTHONUTF8="1",PYTHONNOUSERSITE="1",
                 HOME=str(self.root),NO_PROXY="127.0.0.1,localhost",PYTHON_DOTENV_DISABLED="1")
        for k in ("SYSTEMROOT","WINDIR","TEMP","TMP"):
            if k in os.environ:
                env[k]=os.environ[k]
        start=stamp()
        proc=subprocess.Popen([sys.executable,"-B",str(cli),"--config",str(self.cfg),action],
                              env=env,cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            out,err=proc.communicate(timeout=70)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        assert self.identity["token"] not in out+err and self.device.read_text() not in out+err
        result=json.loads(out) if out else {}
        self.log.append(dict(start=start,ended=stamp(),pid=proc.pid,command=action,exit=proc.returncode,
                             state=result.get("state"),code=result.get("code"),fault=fail_worker))
        print("CLI",action,proc.returncode,result.get("code"),result.get("state"),flush=True)
        assert proc.returncode==(1 if cut else 0), (self.log[-1],len(err))
        if cut:
            assert result["ok"] is False
        return result

    def start(self):
        assert self.run("doctor")["ok"]
        probe=self.run("probe")
        assert probe["state"]=="online" and not probe["disabled"]
        self.device_id=probe["device_id"]

    def order(self,ident="甲",*,start="2.1",target="2.2",devices=None,**limits):
        s=self.s
        refs=[]
        for tag in ("登记表","实施记录"):
            item=s.material(name=tag+".txt",content=f"当前版本 {start}。核实范围为资料准备。",
                            request_id=uuid4().hex)
            refs.append(dict(id=item["id"],version=item["version"],location="第1页"))
        g=s.goal(title=f"客户{ident}从 {start} 升级到 {target}，准备检查表、回退说明与回复草稿",
                 materials=refs,source_id=uuid4().hex,request_id=uuid4().hex)
        save_plan(s,g,request_id=uuid4().hex)
        g=operate(s,reload_goal(s,g),"publish",request_id=uuid4().hex)
        g=operate(s,g,"approve-plan",confirmed=True,plan_digest=g["plan"]["fingerprint"],request_id=uuid4().hex)
        from test_opc_grants import offer,fields
        g=operate(s,g,"authorize",request_id=uuid4().hex,
                  **fields(offer(s,g,devices=devices or [self.device_id],**limits)))
        assert g["authorization"]["permitted"] and g["task"]["ai_execution_confirmed"]
        return g

    def job(self):
        return json.loads((self.dir/"state.json").read_text())["opc"]

    def scan(self,**opts):
        events.cycle(self.s.factory)
        result=self.run("scan",**opts)
        job=self.job()
        if result.get("state") in ("failed","stopped"):
            assert job["stop"]["stopped"] and job["process"]["stopped"]
            folder=self.dir/job["directory"]
            receipt=json.loads((folder/"receipt.json").read_text())
            assert receipt["stop"]==job["stop"] and receipt["receipt"]==job.get("receipt")
            self.timeline.append(dict(step=job["code"],epoch=job["epoch"],generation=job["binding"]["generation"],
                lease_version=job["binding"]["lease_version"],attempt_id=job["binding"]["attempt_id"],
                input_digest=job["binding"]["input_digest"],receipt=result["receipt_id"],outcome=job["stop"]["outcome"],
                local=job.get("saved_at"),observed=job.get("checkpoint",{}).get("observed_at"),
                registered=[dict(kind=f["kind"],sha256=f["sha256"]) for f in job["remote_files"]],
                stopped=job["stop"]["at"],retry_at=job["stop"]["retry_at"],process=job["process"],
                recovered=result.get("reconciled",False),delivery=result.get("delivery")))
        return result


@contextmanager
def endpoint(s):
    with loopback() as (url,wire):
        host=Host(s,url,wire)
        try:
            host.start()
            configure(s)
            yield host
        finally:
            host.close()


def team_snapshot(s,ident):
    with s.factory() as db:
        return {table:[tuple(row) for row in db.execute(text(f"SELECT * FROM {table} WHERE {key}=:id ORDER BY id"),
                      dict(id=ident))] for table,key in (("tasks","id"),("task_events","task_id"),
                      ("task_leases","task_id"),("task_reviews","task_id"),("deliveries","task_id"))}
