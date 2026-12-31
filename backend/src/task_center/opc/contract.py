"""个人凭证没有团队工具。发现和执行使用同一张范围表。"""
import os

PROTOCOL="opc_step_v1"
# 受控试点的独立 Runner 协议版本。其他宿主只可用查询和草稿。
CLIENTS={("codex","1.0.0")}
MODES={"read":["opc:read"],"draft":["opc:read","opc:draft"],"execute":["opc:read","opc:execute"]}
SCHEMAS={}
DESCRIPTIONS={}
SCOPES={}
WRITES=set()


def string(size=128):
    return {"type":"string","minLength":1,"maxLength":size}


def obj(fields,required=None):
    return {"type":"object","properties":fields,"additionalProperties":False,
            "required":list(fields if required is None else required)}


def register(name,mode,description,fields,*,optional=(),write=False):
    if write:
        fields={"request_id":string(),**fields}
        WRITES.add(name)
    SCHEMAS[name]=obj(fields,[k for k in fields if k not in optional])
    DESCRIPTIONS[name]=description
    SCOPES[name]="opc:"+mode


def allowed(credential,name):
    return (os.getenv("TASK_CENTER_OPC_ENABLED")=="1" and credential.id.startswith("opc-")
            and credential.created_by==credential.user_id and not credential.all_projects
            and len(credential.project_ids)==1 and credential.project_ids[0].startswith("opc:p:")
            and credential.task_types==["document"] and credential.scopes in MODES.values()
            and SCOPES.get(name) in credential.scopes)


BOOL={"type":"boolean"}
POSITIVE={"type":"integer","minimum":1}
SHA={"type":"string","pattern":"^[0-9a-f]{64}$"}
DEVICE={"device_key":{**string(),"minLength":32}}
BIND={**DEVICE,"reservation_id":string(),"input_digest":SHA,"grant_version":POSITIVE,
      "goal_version":POSITIVE,"task_version":POSITIVE,"plan_version":POSITIVE}
LEASE={**BIND,"attempt_id":string(),"generation":POSITIVE,"lease_id":string(),"lease_version":POSITIVE}
ISSUE=obj({"kind":{"enum":["checklist","rollback","reply_draft"]},"sha256":SHA,
           "location":string(100),"expected":string(300),"rule":string(60)})
VERDICT=obj({"passed":BOOL,"evidence":string(1200),"issue":ISSUE},["passed","evidence"])
SPECIAL_RESULT=obj({"id":string(3),"passed":BOOL,"location":string(100),"sha256":SHA})
RESULT=obj({"summary":string(8000),"version_from":string(64),"version_to":string(64),
            "special_review":{"type":"array","minItems":1,"maxItems":20,"items":SPECIAL_RESULT},
            "verdicts":{"type":"object","minProperties":1,"maxProperties":20,
                        "propertyNames":{"pattern":"^[A-T]$"},"additionalProperties":VERDICT}},["summary"])
FILES={"type":"array","maxItems":2,"items":obj({"kind":string(),"id":string(),"sha256":SHA})}

register("get_opc_goal","read","查询本人个人目标状态和阻断代码，不读材料或正文。",{"goal_id":string()})
register("draft_opc_goal","draft","为已有个人客户创建草稿。不发布、不授权、不验收。",
         {"source_id":string(),"title":string(300),"customer_id":string(),"due_at":string(64),
          "criteria":{"type":"array","minItems":1,"maxItems":20,"items":string(400)}},
         optional=("criteria",),write=True)
register("opc_device_heartbeat","execute","仅由本人启用的执行端登记真实能力。禁止对话代报。",
         {**DEVICE,"client":string(),"version":string(),"protocol":string(),"enabled":BOOL,"workspace_ready":BOOL,
          "source_check_v1":BOOL,"special_checks_v1":BOOL,"context_refs_v1":BOOL},
         optional=("source_check_v1","special_checks_v1","context_refs_v1"),write=True)
register("list_opc_steps","execute","仅执行端查询已指向本机的就绪预约，不返回材料或其他订单。",DEVICE)
register("report_opc_step","execute","仅当前租约设备逐步回报核验结果和已登记产物，不代本人验收。",
         {**LEASE,"result":RESULT,"files":FILES},write=True)


register("claim_opc_step","execute","仅绑定设备原子领取当前预约，复用主单写租约。",BIND,write=True)
register("renew_opc_step","execute","仅当前设备按原尝试和最新版本短时续租。",LEASE,write=True)
register("stop_opc_step","execute","原设备先核对已登记产物和进程停止，再释放本次写租约。",
         {**LEASE,"stopped":BOOL,"outcome":{"enum":["completed","transient","permission","interrupted","failed"]},
          "inventory":{"enum":["pending","empty","registered"]},"files":FILES,"receipt_id":string(),
          "checkpoint_id":string(),"never_started":{"const":True}},
          optional=("receipt_id","checkpoint_id","never_started"),write=True)

register("put_opc_output","execute","仅当前尝试登记本步必交的 DOCX，文件上限 3 MiB。",
         {**LEASE,"kind":{"enum":["checklist","rollback","reply_draft","document"]},"filename":string(180),
          "sha256":SHA,"content":string(4*1024*1024)},write=True)



LOCAL_FILES={"type":"array","maxItems":2,"items":obj({"kind":string(),"sha256":SHA})}
register("record_opc_checkpoint","execute","原设备声明已停进程、保存结果和本地清单，不等同于平台收到文件或送验。",
         {**LEASE,"round":POSITIVE,"local_digest":SHA,"payload_digest":SHA,"files":LOCAL_FILES,
          "saved_at":string(64),"elapsed_ms":{"type":"integer","minimum":0},"stopped":{"const":True}},write=True)
register("get_opc_step_receipt","execute","仅原设备核对同一尝试、轮次和已登记清单。查询不会续租、补写或派发。",
         {**LEASE,"round":POSITIVE,"epoch":POSITIVE,"renewal_request_id":string()},
         optional=("renewal_request_id",))
