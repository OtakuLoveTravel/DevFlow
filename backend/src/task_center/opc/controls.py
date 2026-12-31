"""本人对单个主任务的控制。停机前不撤写租约，不将文件位置当作业务交付。"""
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from task_center.devices import ONLINE_SECONDS
from task_center.models import now, uid
from task_center.opc import costs, events, leases, recovery, schedule
from task_center.opc.execution import Run, require
from task_center.opc.grants import (Grants, check_plan, current_grant, delivery_round, eligible_devices,
                                    instant, plan_bound, utcnow)
from task_center.opc.models import Control, Output, Reservation, StepLease
from task_center.opc.plans import latest


def pending(db, goal, row=None):
    cmd = db.scalar(select(Control).filter_by(waiting_key=goal.id, goal_id=goal.id, task_id=goal.task_id))
    if cmd and (not row or cmd.execution_id == row.id):
        return cmd


def balance(info):
    return {k:info[k] for k in ("pending","unknown","reserved_seconds","commitments","actual","ledger_version")}


def snapshot(db, goal, row):
    if not row:
        return dict(source="no_writer", local_files=[], registered=[])
    r = db.get(Reservation,row.reservation_id)
    require(row.task_id == goal.task_id and r.goal_id == goal.id and r.attempt_id == row.attempt_id,
            "LEASE_CONFLICT","控制对象已变化")
    saved = recovery.checkpoint(db,row.attempt_id)
    registered = [dict(id=o.file_id,kind=o.kind,sha256=o.sha256) for o in db.scalars(
        select(Output).filter_by(attempt_id=row.attempt_id).order_by(Output.kind))]
    return dict(source="device",device_id=row.device_id,code=r.code,epoch=row.epoch,
                attempt_id=row.attempt_id,generation=row.generation,lease_version=row.lease_version,
                directory=None if row.stop and row.stop.get("never_started") else
                    f"{row.task_id}/opc/{goal.id}/{recovery.round_for(db,r)}/{row.attempt_id}/outputs",
                local_files=saved["files"] if saved else [], checkpoint_id=saved["id"] if saved else None,
                registered=registered,receipt_id=row.receipt["id"] if row.receipt else None,
                stopped_at=row.stopped_at,outcome=row.stop.get("outcome") if row.stop else None,
                never_started=bool(row.stop and row.stop.get("never_started")))


def choices(run, waiting):
    if run.space.status!="active":
        return []
    if waiting:
        return [] if waiting.action=="cancel" else ["cancel"]
    status = run.task["status"]
    if status=="paused":
        return ["resume","cancel"]
    if status=="pending_review":
        return ["cancel"]
    if status not in ("todo","in_progress"):
        return []
    result = ["pause","cancel"]
    if run.task["ai_execution_confirmed"] or "held_result" in run.states.values():
        result.insert(1,"takeover")
    return result


def view(run):
    db,goal = run.db,run.goal
    waiting = pending(db,goal)
    history = []
    for cmd in db.scalars(select(Control).filter_by(goal_id=goal.id).order_by(Control.version.desc())):
        fields = ("version","action","reason","state","checks","proof","created_at","applied_at","stopped_at")
        entry = {k:getattr(cmd,k) for k in fields}
        if cmd == waiting:
            entry["proof"] = snapshot(db,goal,db.get(StepLease,cmd.execution_id))
        history.append(entry)
    return dict(actions=choices(run,waiting),waiting=bool(waiting),latest=history[0] if history else None,
                history=history,budget=balance(costs.summary(db,goal)),
                remaining=[k for k,s in run.states.items() if s!="passed"] if run.task["status"] not in
                          ("accepted","cancelled") else [])


def resume_checks(svc, space, goal, run, info):
    at = utcnow()
    # 恢复只回到本人办理。原授权、设备选择和主单确认一律不自动恢复。
    reason = check_plan(svc,space,goal,{**run.task,"status":"in_progress"},run.plan,at)
    grant = current_grant(svc.db,goal)
    require(not reason and all(run.available.values()) and not svc._leased(goal)
            and not schedule.active(svc.db,goal) and not info["reserved_seconds"]
            and not run.task["ai_execution_confirmed"] and (not grant or grant.action=="revoked"),
            "RESUME_BLOCKED","请核对原端停机、计划、岗位与有效期，确认无在途执行后再恢复")
    devices = eligible_devices(svc.db,space,goal.materials,run.spec)
    online = [k for k,(d,_) in devices.items() if "opc_workspace_ready" in d.capabilities
              and instant(d.last_seen_at)>at-timedelta(seconds=ONLINE_SECONDS)]
    return dict(plan_version=run.plan.version,roles=run.spec["role_versions"],owner=space.owner_id,
                online_devices=sorted(online),grant_version=grant.version if grant else 0,
                manual_only=True,automatic_limit=costs.money(info,"execution")[0],budget=balance(info))


def apply(svc, space, goal, cmd, row=None):
    db = svc.db
    main = leases.main_row(db,goal)
    require(not (main and main["active"]) and not schedule.active(db,goal) and cmd.owner_id==space.owner_id
            and cmd.task_id==goal.task_id and latest(db,goal).id==cmd.plan_id,
            "STOP_REQUIRED","须核实原端停机、当前计划和在途预约")
    if cmd.execution_id:
        require(row and cmd.execution_id==row.id and row.stopped_at and row.stop and row.stop["stopped"],
                "STOP_REQUIRED","原端未提交同一次执行的停止证明")
    task = svc.task(space,goal)
    if task["ai_execution_confirmed"]:
        svc.action(space,goal,task,"set_ai_execution",ai_execution_confirmed=False)
        task = svc.task(space,goal)
    if cmd.action in ("pause","cancel"):
        svc.action(space,goal,task,cmd.action,reason=cmd.reason)
    elif cmd.action=="resume":
        svc.action(space,goal,task,"resume",start_date=utcnow().astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat(),
                   due_date=goal.due_at[:10])
    if cmd.action in ("takeover","resume","cancel"):
        # 保留已收结果及原回执，不自动采纳，不让新尝试写进旧目录。
        run = Run(svc,space,goal,task,latest(db,goal))
        for code in run.nodes:
            a = run.current(code)
            if a and (a.state=="held_result" or cmd.action=="cancel" and a.mode=="manual"
                      and a.state in ("running","reported")):
                a.state,a.opinion,a.updated_at = "returned","保留历史，未采纳本次结果",now()
    cmd.proof = dict(snapshot(db,goal,row),budget=balance(costs.summary(db,goal)))
    cmd.stopped_at = row.stopped_at if row else None
    cmd.state,cmd.waiting_key,cmd.applied_at = "applied",None,now()
    db.flush()


def finish_stop(svc, space, goal, row):
    cmd = pending(svc.db,goal,row)
    if cmd:
        apply(svc,space,goal,cmd,row)
        if cmd.action=="cancel":
            events.close_goal(svc.db,goal,"cancelled")


class Controls(Grants):
    def status(self, goal_id):
        space = self.home(active=False)
        goal = self.find(space,goal_id)
        task = self.task(space,goal)
        plan = latest(self.db,goal)
        require(plan,"PLAN_REQUIRED","请先保存计划")
        return view(Run(self,space,goal,task,plan))

    def control(self, goal_id, data):
        with self._transaction():
            space,goal,run,receipt = self._begin(goal_id,"control",data)
            if not run:
                return self.view(space,goal)
            require(data.confirmed,"OWNER_CONFIRMATION","请本人确认本次操作")
            self.request(space,goal,run,data.action,data.reason)
            return self._finish(space,goal,receipt)

    def request(self,space,goal,run,action,reason):
        """调用方已在本人写事务核实版本和确认。决策卡暂停和目标控制共用一个停机流程。"""
        db = self.db
        costs.lock(db,goal)
        old = pending(db,goal)
        require(action in choices(run,old),"CONTROL_STATE","当前状态不能这样操作，请刷新并核对原端")
        previous = db.scalar(select(Control).filter_by(goal_id=goal.id).order_by(Control.version.desc()))
        version = 1+(previous.version if previous else 0)
        grant = current_grant(db,goal)
        info = costs.summary(db,goal)
        checks = dict(plan_version=run.plan.version,grant_version=grant.version if grant else 0,budget=balance(info))
        if action=="resume":
            checks = resume_checks(self,space,goal,run,info)
        schedule.release_pending(db,goal,"control")
        db.flush()
        active = schedule.active(db,goal)
        row = leases.row_for(db,active) if active else None
        main = leases.main_row(db,goal)
        require((not active and not (main and main["active"])) or (row and leases.matches(main,row)
                and row.status in (*leases.ACTIVE,"stop_unknown") and not row.stopped_at
                and (not old or old.execution_id==row.id)), "STOP_REQUIRED","原写入绑定未能核实，保留保护")
        if old:
            old.state,old.waiting_key = "superseded",None
            db.flush()
        if grant and grant.action in ("approved","authorized"):
            bound = plan_bound(space,goal,run.plan,delivery_round(db,goal))
            self._record(goal,run.plan,"revoked",dict(bound=bound,reason=reason,control=version))
        cmd = Control(id=uid(),goal_id=goal.id,task_id=goal.task_id,owner_id=space.owner_id,
                      plan_id=run.plan.id,version=version,action=action,reason=reason,checks=checks,
                      state="waiting_stop",execution_id=row.id if row else None,waiting_key=goal.id if row else None,
                      proof=snapshot(db,goal,row),created_at=now())
        db.add(cmd)
        if row:
            leases.uncertain(db,goal,active,row)
        else:
            if "held_result" in run.states.values():
                held = next(run.current(k) for k,v in run.states.items() if v=="held_result")
                row = db.scalar(select(StepLease).filter_by(task_id=goal.task_id,attempt_id=held.id))
                require(row and row.stopped_at,"STOP_REQUIRED","保全记录尚未核实")
                cmd.execution_id = row.id
            apply(self,space,goal,cmd,row)
        return cmd.state=="waiting_stop"
