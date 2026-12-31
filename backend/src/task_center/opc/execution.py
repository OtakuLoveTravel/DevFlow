"""步骤视图从依赖和最新尝试重建。主单只走 TaskService，不派生团队子单。"""
from collections import defaultdict
from copy import deepcopy
from hashlib import file_digest
from pathlib import Path
import re

from sqlalchemy import select

from task_center import files
from task_center.core.errors import AppError
from task_center.models import File, now, uid
from task_center.opc.goals import digest, missing
from task_center.opc.models import Attempt, Output, Plan, Step
from task_center.opc.plans import Plans, latest, validate_sources
from task_center.opc.special_checks import bind_checks, context_only, context_refs
from task_center.agent_runner.opc_document import special_review
from task_center.opc.roles import Roles
from task_center.opc.service import _version


ATTACHMENTS = {"S3": ("checklist", "rollback"), "S4": ("reply_draft",), "D1": ("document",)}
RETRY_STATES = {"ready", "returned", "invalid", "failed"}


def require(test, code, message, status=409):
    if not test:
        raise AppError(code, message, status)


def reference(out):
    return dict(id=out.file_id, kind=out.kind, filename=out.filename, sha256=out.sha256,
                customer_id=out.customer_id, attempt_id=out.attempt_id)


def checked_file(db, goal, ref):
    f = File.__table__.c
    row = db.execute(select(f.filename,f.text,f.sha256,f.storage_key,f.content_type,f.size)
                     .where(f.id==ref["id"],f.task_id==goal.task_id,f.kind=="output",f.ready.is_(True),
                            f.created_by==goal.owner_id)).mappings().one_or_none()
    if not row or ref["customer_id"] != goal.customer_id:
        missing()
    require(row["filename"]==ref["filename"] and row["sha256"]==ref["sha256"]
            and re.fullmatch("[0-9a-f]{32}", row["storage_key"] or ""), "FILE_CHANGED","文件索引已变化")
    path = files.DATA_DIR/"files"/row["storage_key"]
    try:
        require(not path.is_symlink() and path.is_file() and path.stat().st_size==row["size"],
                "FILE_CHANGED", "文件缺失或已变更")
        with path.open("rb") as stream:
            require(file_digest(stream,"sha256").hexdigest()==ref["sha256"], "FILE_CHANGED","产物摘要不匹配")
    except OSError as exc:
        raise AppError("FILE_CHANGED", "请核对已上传的产物", 409) from exc
    return path,row


class Run:
    """本次请求的有效步骤与可用动作。历史尝试不因重做或补充来源而删除。"""
    def __init__(self, svc, space, goal, task, plan):
        self.svc,self.db,self.space,self.goal,self.task,self.plan = svc,svc.db,space,goal,task,plan
        self.spec = plan.snapshot
        self.nodes = {n["id"]:n for n in self.spec["nodes"]}
        self.attempts = defaultdict(list)
        self.outputs = defaultdict(list)
        self.states = {}
        self.inputs = {}
        for a in self.db.scalars(select(Attempt).filter_by(goal_id=goal.id).order_by(Attempt.generation.desc())):
            self.attempts[a.code].append(a)
        for out in self.db.scalars(select(Output).join(Attempt, Attempt.id==Output.attempt_id)
                                   .where(Attempt.goal_id==goal.id).order_by(Output.kind)):
            self.outputs[out.attempt_id].append(reference(out))
        for code in self.nodes:
            self.state(code)
        self.occupied = any(s in ("running","reported","stopping","reserved") for s in self.states.values())
        from task_center.opc.quality import waiting
        self.quality_pending = bool(waiting(self.db,goal))
        self.active = space.status=="active" and task["status"] in ("todo","in_progress") and not self.quality_pending
        if self.spec.get("reapproval"):
            from task_center.opc.grants import current_grant, delivery_round, plan_bound
            from task_center.opc.autonomy import applicable_scope
            grant = current_grant(self.db, goal)
            scope = applicable_scope(self.db, space, goal, plan, grant)
            self.active = bool(self.active and grant and scope
                               and grant.action in ("approved", "authorized") and grant.created_by == goal.owner_id
                               and scope.get("bound") == plan_bound(space, goal, plan, delivery_round(self.db, goal))
                               and grant.fingerprint == digest(grant.snapshot))
        self.available = {k:r["enabled"] for k,r in
                          ((k,Roles(self.db,svc.actor).current_role(space,k)) for k in self.spec["roles"])}

    def current(self,code):
        return self.attempts[code][0] if self.attempts[code] else None

    def state(self, code):
        if code in self.states:
            return self.states[code]
        n = self.nodes[code]
        for parent in n["requires"]:
            self.state(parent)
        deps = {k:self.current(k).id if self.states[k]=="passed" else None for k in n["requires"]}
        inputs = dict(customer_id=self.goal.customer_id, goal=self.goal.id, title=self.goal.title,
                      role_version=self.spec["role_versions"][n["role"]], role=n["role"], code=code,
                      materials=[m for m in self.goal.materials if m["id"] in n["materials"]],
                      criteria={k:self.spec["criteria"][k] for k in n["criteria"]},
                      check=n["check"], outputs=n["outputs"], predecessors=deps)
        if code in ("S3","S5") and self.spec.get("special_checks"):
            inputs["special_digest"] = digest(self.spec["special_checks"])
        context = context_refs(self.spec)
        if context and code in ("S1","S3","S5"):
            inputs["context_refs"] = context
        attempt = self.current(code)
        # 为以前冻结的版本保留原始输入契约。重新办理时总是写入本次真实依据。
        if deps and (not attempt or "evidence_digests" in attempt.inputs or attempt.inputs.get("predecessors")!=deps):
            inputs["evidence_digests"] = {k:digest([self.current(k).input_digest,self.current(k).result,
                          self.outputs[ident]]) if ident else None for k,ident in deps.items()}
        self.inputs[code]=inputs
        conflict = code=="S1" and any(gap["reason"]=="version_conflict" for gap in self.spec["gaps"])
        if None in deps.values() or conflict or (code=="S1" and not inputs["materials"]):
            state="waiting"
        elif attempt and attempt.input_digest != digest(inputs):
            state="invalid"
        else:
            state=attempt.state if attempt else "ready"
        self.states[code]=state
        return state

    def actions(self,code):
        if not self.active or self.task["ai_execution_confirmed"]:
            return []
        state=self.states[code]
        if not self.available[self.nodes[code]["role"]]:
            return []
        if state in RETRY_STATES and not self.occupied:
            return ["start"]
        attempt=self.current(code)
        if state=="running" and attempt.mode=="manual":
            return ["report","return"]+(["upload"] if code in ATTACHMENTS else [])
        if state=="reported" and attempt.mode=="manual":
            return ["verify","return"]
        if state=="passed" and not self.occupied:
            return ["return"]
        return []

    def attempt_view(self,a):
        return dict(id=a.id,generation=a.generation,plan_id=a.plan_id,mode=a.mode,state=a.state,
                    input_digest=a.input_digest,inputs=a.inputs,result=a.result,opinion=a.opinion,
                    started_at=a.started_at,updated_at=a.updated_at,files=self.outputs[a.id])

    def view(self):
        steps=[]
        for code,n in self.nodes.items():
            a=self.current(code)
            steps.append(dict(id=code,state=self.states[code],actions=self.actions(code),enabled=self.available[n["role"]],
                              missing_inputs=code=="S1" and not self.goal.materials,
                              waiting_for=[k for k in n["requires"] if self.states[k]!="passed"],
                              required_files=ATTACHMENTS.get(code,()),attempt=self.attempt_view(a) if a else None,
                              history=[self.attempt_view(i) for i in self.attempts[code][1:]]))
        pack=self.current("S6").result if self.states.get("S6")=="passed" else None
        phase={"draft":"planned","todo":"published","in_progress":"ready_to_submit" if pack else "working"}
        return dict(steps=steps,state=phase.get(self.task["status"],self.task["status"]),manifest=pack)

    def check_sources(self):
        require(self.goal.materials == self.spec["materials"],"INPUT_CHANGED","目标材料已更新，请重核计划")
        validate_sources(self.db,self.space,self.goal,self.goal.materials)

    def check_predecessors(self, code, seen=None):
        from task_center.opc.delivery import verify_receipt
        if seen is None:
            seen=set()
        for parent in self.nodes[code]["requires"]:
            if parent in seen:
                continue
            a=self.current(parent)
            require(a and self.states[parent]=="passed" and a.inputs==self.inputs[parent]
                    and digest(a.inputs)==a.input_digest,"EVIDENCE_CHANGED","前置步骤已失效，请核对版本")
            self.check_predecessors(parent,seen)
            self.check_outputs(parent,a)
            if a.mode=="auto":
                verify_receipt(self,parent,a)
            seen.add(parent)

    def require_node(self, code, action):
        if code not in self.nodes:
            missing()
        if not self.available[self.nodes[code]["role"]]:
            raise AppError("ROLE_DISABLED", "岗位已停用，请核对配置",409)
        if action=="start" and self.occupied:
            raise AppError("STEP_BUSY","请先完成或退回当前尝试",409)
        require(action in self.actions(code),"STEP_NOT_READY","当前步骤尚不可办理，请核对前置、输入和状态")
        self.check_sources()
        if action=="start":
            self.check_predecessors(code)

    def match(self, code, data):
        attempt=self.current(code)
        require(attempt and data.attempt_id==attempt.id and attempt.input_digest==digest(self.inputs[code])
                and getattr(data,"input_digest",attempt.input_digest)==attempt.input_digest,
                "ATTEMPT_CHANGED","本次尝试或输入已变化，请刷新")
        return attempt

    def check_outputs(self, code, attempt):
        refs = self.outputs[attempt.id]
        required = ATTACHMENTS.get(code,())
        require(len(refs)==len(required) and {r["kind"] for r in refs}==set(required),
                "STEP_FILE_MISSING","请先上传本步骤的全部必交文件")
        if not required:
            return
        require(len({r["sha256"] for r in refs})==len(required),"STEP_DUPLICATE","请分别提交检查表和回退说明")
        version=self.current("S1").result if code=="S3" else {}
        for ref in refs:
            _, stored=checked_file(self.db,self.goal,ref)
            body=stored["text"] or ""
            if code=="D1":
                require(body.strip(),"STEP_FILE_MISSING","请提交可核验的文档正文")
            if code=="S3":
                for value in (version["version_from"],version["version_to"]):
                    require(re.search(r"(?<![\d.])"+re.escape(value)+r"(?!\d|\.\d)",body),
                            "VERSION_EVIDENCE","检查表和回退说明均须列出相同的起始和目标版本")
            if code=="S4":
                require(re.search("草稿|draft",body,re.I) and re.search("尚未实施|未实施|not implemented",body,re.I)
                        and not re.search("已实施|已发送|已升级|already implemented",body,re.I),
                        "DRAFT_ONLY","请标明回复草稿、尚未实施，不能宣称已实施或已发送")

    def checked_special(self, result, *, manual=False):
        checks = self.spec.get("special_checks")
        if not checks:
            return {}
        attempt = self.current("S3")
        require(attempt and self.states["S3"] == "passed", "EVIDENCE_CHANGED", "请核对本轮检查表")
        self.check_outputs("S3", attempt)
        ref = next(f for f in self.outputs[attempt.id] if f["kind"] == "checklist")
        _, stored = checked_file(self.db, self.goal, ref)
        rows, issues = special_review(dict(ref, text=stored["text"] or ""), checks)
        if issues:
            raise AppError("REVIEW_INCOMPLETE", "请退回文档员补正专项核查项。" + "，".join(
                item[1] for item in issues[:5]), 409)
        if manual:
            result["special_review"] = rows
        require(rows == result.get("special_review"), "REVIEW_INCOMPLETE", "专项意见与本轮检查表不一致")
        return dict(special_checks=checks, special_review=rows)

    def manifest(self):
        self.check_sources()
        require(all(self.states[k]=="passed" for k in self.nodes if k!="S6"),
                "EVIDENCE_INCOMPLETE","存在未核验或失效的步骤")
        steps,refs=[],[]
        for k in self.nodes:
            if k=="S6":
                continue
            a=self.current(k)
            require(a.inputs==self.inputs[k] and digest(a.inputs)==a.input_digest,
                    "EVIDENCE_CHANGED","前置步骤的输入已变化，请重核")
            self.check_outputs(k,a)
            if a.mode=="auto":
                from task_center.opc.delivery import verify_receipt
                verify_receipt(self,k,a)
            steps.append(dict(code=k,attempt_id=a.id,generation=a.generation,input_digest=a.input_digest,
                              result_digest=digest(a.result),opinion=a.opinion))
            refs.extend(self.outputs[a.id])
        if "D1" in self.nodes:
            checks={"A":dict(passed=True,evidence=self.current("D1").result["summary"])}
        else:
            checks=self.current("S5").result["verdicts"]
        require(set(checks)==set(self.spec["criteria"]) and
                all(v.get("passed") is True and str(v.get("evidence") or "").strip() for v in checks.values()),
                "REVIEW_INCOMPLETE","所有验收项都需要有效复核意见")
        extra=self.checked_special(self.current("S5").result) if self.spec.get("special_checks") else {}
        return dict(**extra,plan_id=self.plan.id,steps=steps,files=refs,criteria=checks,materials=self.goal.materials,
                    versions=self.current("S1").result if "S1" in self.nodes else {},
                    review_disclosure=self.spec["review_disclosure"])


def execution_view(svc,space,goal,task,plan,view):
    view.update(criteria_map={chr(65+i):c for i,c in enumerate(goal.criteria)},execution=None,delivery_gaps=[])
    if not plan:
        return
    run=Run(svc,space,goal,task,plan)
    from task_center.opc import quality
    from task_center.opc import controls
    view["control"]=controls.view(run)
    view["quality"]=quality.view(run)
    view["execution"]=run.view()
    from task_center.opc.delivery import delivery_gaps
    view["delivery_gaps"]=delivery_gaps(run)
    actions=view["allowed_actions"]
    if space.status=="active" and task["status"]=="draft" and all(run.available.values()):
        actions.append("publish")
    if not task["ai_execution_confirmed"] and "S1" in run.nodes and (run.active or (space.status=="active" and task["status"]=="draft")) and not run.occupied:
        actions.append("sources")


class Execution(Plans):
    def _begin(self, goal_id, operation, data, extra=None):
        self._event_kind=operation
        space=self.home()
        goal=self.find(space,goal_id)
        receipt=self._receipt("step",data.request_id,goal.id,operation,digest(data.model_dump()),extra)
        if receipt.result_id:
            require(receipt.result_id==goal.id,"VERSION_CONFLICT","请确认请求对应的目标")
            return space,goal,None,receipt
        task=self.task(space,goal)
        _version(goal.version,data.expected_version)
        _version(task["version"],data.task_version)
        plan=latest(self.db,goal)
        require(plan,"PLAN_REQUIRED","请先保存办理计划")
        _version(plan.version,data.plan_version)
        if operation!="control":
            from task_center.opc.controls import pending
            require(not pending(self.db,goal),"STOP_REQUIRED","正在等待原端提交停机证明")
        return space,goal,Run(self,space,goal,task,plan),receipt

    def _finish(self,space,goal,receipt):
        self._save(receipt,space.id,goal.id)
        goal.version+=1
        self.db.flush()
        from task_center.opc.events import enqueue
        from task_center.opc.schedule import release_pending
        release_pending(self.db,goal,self._event_kind)
        if self._event_kind in ("publish", "sources") and self.task(space,goal)["status"] != "draft":
            from task_center.opc.decisions import sync
            sync(self.db, space, goal, latest(self.db, goal))
        enqueue(self.db,goal,self._event_kind,receipt.id)
        if self._event_kind in ("review","control"):
            status=self.task(space,goal)["status"]
            if status in ("accepted","cancelled"):
                from task_center.opc.events import close_goal
                close_goal(self.db,goal,status)
        return self.view(space,goal)

    def action(self,space,goal,task,action,**details):
        with self.ledger(space,goal.customer_id) as svc:
            return svc.action(goal.task_id,action,dict(expected_version=task["version"],**details))

    def publish(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"publish",data)
            if not run:
                return self.view(space,goal)
            run.check_sources()
            require(all(run.available.values()),"ROLE_DISABLED","请先处理停用岗位")
            require(run.task["status"]=="draft","INVALID_TRANSITION","仅草稿可发布")
            self.action(space,goal,run.task,"publish")
            return self._finish(space,goal,receipt)

    def sources(self,goal_id,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"sources",data)
            if not run:
                return self.view(space,goal)
            require("S1" in run.nodes and not run.occupied and not run.quality_pending and run.task["status"] in ("draft","todo","in_progress")
                    and not run.task["ai_execution_confirmed"], "INPUT_LOCKED","请先结束在途尝试并撤销执行授权")
            refs=self.evidence(space,goal.customer_id,data.materials)
            require(refs and refs!=goal.materials,"INPUT_UNCHANGED","请明确选择新的材料或版本")
            self.replace_sources(goal,run,refs)
            return self._finish(space,goal,receipt)

    def replace_sources(self,goal,run,refs,*,reapproval=False):
        from task_center.opc.plans import compare
        from task_center.opc import advice
        if run.current("S1"):
            from task_center.opc.quality import remember
            remember(run,[run.plan.id,refs],"sources","sources_changed",["S1"],note="本人核对了新版材料")
        goal.materials=refs
        spec=deepcopy(run.spec)
        spec.pop("fingerprint")
        for n in spec["nodes"]:
            if n["id"] in ("S1","Q1","S5"):
                n["materials"]=[r["id"] for r in refs]
        spec.update(materials=refs,goal_version=goal.version,previous_version=run.plan.version,
                    input_digest=digest([goal.title,goal.customer_id,goal.criteria,refs,goal.due_at]),
                    task_version=run.task["version"],gaps=[],ready=["S1","S2"])
        spec.pop("proposal_id",None)
        spec["cost"]=dict(max_minutes=spec["policy"]["max_minutes"],model_calls=0)
        materials=validate_sources(self.db,run.space,goal,refs)
        bind_checks(spec, materials)
        reason=advice.gap(materials)
        spec.update(intent="request_decision" if reason else "propose_plan",
                    gaps=[dict(step="S1",reason=reason)] if reason else [],
                    ready=["S2"] if reason else ["S1","S2"],
                    affected=advice.affected(spec["nodes"],["S1"] if reason else []))
        if reapproval:
            spec["reapproval"]=True
        spec["authorization_diff"]=advice.delta(run.plan,spec)
        spec["changes"]=compare(run.plan,spec)
        spec["fingerprint"]=digest(spec)
        plan=Plan(id=uid(),goal_id=goal.id,version=run.plan.version+1,previous_id=run.plan.id,
                  reason="本人变更材料版本",snapshot=spec,created_at=now())
        self.db.add(plan)
        self.db.flush()
        self.db.add_all(Step(id=uid(),plan_id=plan.id,code=n["id"],definition=n) for n in spec["nodes"])

    def allocate(self,run,code,mode="manual"):
        latest_attempt=run.current(code)
        inputs=run.inputs[code]
        stamp=now()
        attempt=Attempt(id=uid(),goal_id=run.goal.id,plan_id=run.plan.id,code=code,
                        generation=latest_attempt.generation+1 if latest_attempt else 1,mode=mode,
                        state="running",inputs=inputs,input_digest=digest(inputs),
                        result={},opinion="",started_at=stamp,updated_at=stamp)
        self.db.add(attempt)
        return attempt

    def start(self,goal_id,code,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"start:"+code,data)
            if not run:
                return self.view(space,goal)
            run.require_node(code,"start")
            require(not run.task["ai_execution_confirmed"],"INPUT_LOCKED","请先接管自动执行")
            if run.task["status"]=="todo":
                self.action(space,goal,run.task,"start")
            attempt=self.allocate(run,code)
            if code=="S6":
                attempt.state="passed"
                attempt.result=run.manifest()
                attempt.opinion="已核对前置产物，等待本人确认送验"
            return self._finish(space,goal,receipt)

    def validate_result(self,run,code,attempt,result):
        run.check_outputs(code,attempt)
        expected={"summary"}
        if code=="S1":
            expected.update(("version_from","version_to"))
            start,end=result.get("version_from"),result.get("version_to")
            require(start and end and start!=end,"VERSION_EVIDENCE","请提供不同的起始与目标版本")
            sources=validate_sources(self.db,run.space,run.goal,run.goal.materials)
            context = attempt.inputs.get("context_refs", [])
            if context:
                require(context == context_only(sources), "VERSION_EVIDENCE", "请重新核对版本依据和补充资料")
                sources = [m for i,m in enumerate(sources, 1) if f"M{i}" not in context]
                from task_center.opc.advice import versions
                require(sources and all(versions(m.content) == [start] for m in sources),
                        "VERSION_EVIDENCE", "请核对每份起始版本依据")
            require(any(re.search(r"(?<![\d.])"+re.escape(start)+r"(?!\d|\.\d)",s.content) for s in sources),
                    "VERSION_EVIDENCE","起始版本必须能定位到授权材料")
            result["citations"]=[m for i,m in enumerate(run.goal.materials, 1) if f"M{i}" not in context]
            expected.add("citations")
        if code=="S2":
            require(not re.search(r"\d+\.\d+",result["summary"]),"SKELETON_VERSION","骨架不得包含客户版本")
        if code=="Q1":
            from task_center.opc.advice import versions
            sources = validate_sources(self.db,run.space,run.goal,attempt.inputs["materials"])
            first = run.current("S1")
            require(first and sources and all(versions(s.content)==[first.result["version_from"]] for s in sources),
                    "VERSION_EVIDENCE","交叉核对结果和原材料不一致")
            result["checked"] = [s.sha256 for s in sources]
            expected.add("checked")
        if code=="S5":
            expected.add("verdicts")
            require(set(result.get("verdicts") or {})==set(run.spec["criteria"]),
                    "REVIEW_INCOMPLETE","请按每个验收项给出结论与证据")
            for key in ("S3","S4"):
                run.check_outputs(key,run.current(key))
            if run.spec.get("special_checks"):
                if attempt.mode=="manual":
                    run.checked_special(result,manual=True)
                require(result.get("special_review"),"REVIEW_INCOMPLETE","专项核查项均须提供逐项复核证据")
                expected.add("special_review")
        require(set(result)==expected,"STEP_RESULT","结果字段与本步骤不匹配",422)
        role=run.spec["roles"][run.nodes[code]["role"]]
        if role["evidence_index"]:
            result["evidence_index"]=dict(sources=[r["sha256"] for r in attempt.inputs["materials"]],
                                          predecessors=attempt.inputs["predecessors"],
                                          files=[r["sha256"] for r in run.outputs[attempt.id]])
        return result

    def report(self,goal_id,code,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"report:"+code,data)
            if not run:
                return self.view(space,goal)
            run.require_node(code,"report")
            a=run.match(code,data)
            result=data.model_dump(include={"summary","version_from","version_to","verdicts"},exclude_none=True)
            a.result=self.validate_result(run,code,a,result)
            a.state,a.updated_at="reported",now()
            return self._finish(space,goal,receipt)

    def verify(self,goal_id,code,data):
        with self._transaction():
            space,goal,run,receipt=self._begin(goal_id,"verify:"+code,data)
            if not run:
                return self.view(space,goal)
            passed=data.decision=="pass"
            run.require_node(code,"verify" if passed else "return")
            a=run.match(code,data)
            if passed:
                run.check_outputs(code,a)
                if code=="S5":
                    run.checked_special(a.result)
                    require(all(v["passed"] for v in a.result["verdicts"].values()),
                            "REVIEW_INCOMPLETE","有未通过项，请退回相应步骤")
            if not passed:
                from task_center.opc.quality import remember
                remember(run,a.id,"manual","manual_return",[code],note=data.opinion)
            a.state,a.opinion,a.updated_at=("passed" if passed else "returned"),data.opinion,now()
            # 主单进度只按有效结果计数，返工后重新读依赖。中间结果不写交付或工时。
            self.db.flush()
            refreshed=Run(self,space,goal,run.task,run.plan)
            progress=sum(s=="passed" for s in refreshed.states.values())*15
            self.action(space,goal,run.task,"progress",progress=progress,note=code+" "+data.opinion)
            return self._finish(space,goal,receipt)

    async def upload(self,goal_id,code,data,upload):
        space=self.home()
        goal=self.find(space,goal_id)
        if goal.customer_id!=data.customer_id:
            missing()
        inspection=await files.inspect_upload(upload)
        path=None
        try:
            with self._transaction():
                space,goal,run,receipt=self._begin(goal_id,"upload:"+code,data,[inspection[0],inspection[1][1]])
                if not run:
                    return self.view(space,goal)
                if goal.customer_id!=data.customer_id:
                    missing()
                run.require_node(code,"upload")
                a=run.match(code,data)
                require(data.kind in ATTACHMENTS[code] and not any(o["kind"]==data.kind for o in run.outputs[a.id]),
                        "OUTPUT_CONFLICT","文件类型不符或已上传，请退回重做后再交新版本")
                require(Path(inspection[0]).suffix.lower()==".docx" and inspection[1][2][1].strip(),
                        "DOCUMENT_FORMAT_UNSUPPORTED","请提供含正文、可核对版本的 DOCX 文件",422)
                with self.ledger(space,goal.customer_id) as service:
                    task=service._load(goal.task_id,True)
                    files.validate_agent_filename(task,inspection[0])
                    stored=await files.store_inspected(service,upload,inspection,task.id,"output",False,True)
                    record=service.db.get(File,stored["id"])
                    path=files.DATA_DIR/"files"/record.storage_key
                    self.db.add(Output(id=uid(),attempt_id=a.id,customer_id=goal.customer_id,kind=data.kind,
                                       file_id=record.id,filename=record.filename,sha256=record.sha256,created_at=now()))
                a.updated_at=now()
                return self._finish(space,goal,receipt)
        except BaseException:
            if path:
                path.unlink(missing_ok=True)
            raise

    def download(self,goal_id,file_id):
        space=self.home(active=False)
        goal=self.find(space,goal_id)
        self.task(space,goal)
        out=self.db.scalar(select(Output).join(Attempt,Attempt.id==Output.attempt_id)
                           .where(Attempt.goal_id==goal.id,Output.file_id==file_id,Output.customer_id==goal.customer_id))
        if not out:
            missing()
        return checked_file(self.db,goal,reference(out))
