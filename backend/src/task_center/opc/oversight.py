"""本人的开放范围、脱敏告警和逐单追溯。所有写入由当前空间和最新影响范围决定。"""
from collections import defaultdict

from sqlalchemy import func,select

from task_center.models import Task,now,uid
from task_center.opc import costs,events,gates,trace
from task_center.opc.controls import Controls
from task_center.opc.execution import Run,require
from task_center.opc.goals import digest,missing
from task_center.opc.grants import instant,utcnow
from task_center.opc.models import (BusinessEvent,Control,CostCall,CostRecord,Decision,Gate,Goal,Grant,Replay,
                                    Reservation,StepDenial,StepLease,Wake)
from task_center.opc.plans import latest
from task_center.opc.service import _version


def mapped(space):
    t=Task.__table__.c
    return (select(Goal.id,t.number,t.status,t.version,Goal.version.label("goal_version"),t.ai_execution_confirmed)
        .join(Task.__table__,t.id==Goal.task_id)
        .where(Goal.space_id==space.id,Goal.owner_id==space.owner_id,t.project_id==space.project_id,
               t.owner_team_id==space.team_id,t.customer_id==Goal.customer_id,t.type=="document",
               t.created_by==space.owner_id,t.assignee_id==space.owner_id,t.acceptor_id==space.owner_id))


def empty():
    return dict(decisions=0,oldest_seconds=0,backlog=0,active=0,waiting_stop=0,expired=0,denied=0,
                duplicates=0,pending_costs=0,unpriced=0)


def collect(db,space,number=None):
    """只读。在限定目标集合上分组，避免对历史每一单查询整份计划、材料和附件。"""
    scope=mapped(space)
    if number is not None:
        scope=scope.where(Task.__table__.c.number==number)
    scope=scope.subquery()
    ids=select(scope.c.id)
    tasks={r.id:r for r in db.execute(select(scope).order_by(scope.c.id))}
    metrics={k:empty() for k in tasks}
    now_at=utcnow()
    for ident,n,first in db.execute(select(Decision.goal_id,func.count(),func.min(Decision.created_at)).where(
            Decision.goal_id.in_(ids),Decision.state=="open").group_by(Decision.goal_id)):
        metrics[ident].update(decisions=n,oldest_seconds=max(0,int((now_at-instant(first)).total_seconds())))
    for ident,count in db.execute(select(Replay.goal_id,func.sum(Replay.count)).where(
            Replay.goal_id.in_(ids)).group_by(Replay.goal_id)):
        metrics[ident]["duplicates"]=count
    for ident,count in db.execute(select(Reservation.goal_id,func.count()).select_from(StepDenial)
            .join(StepLease,StepLease.id==StepDenial.execution_id)
            .join(Reservation,Reservation.id==StepLease.reservation_id)
            .where(Reservation.goal_id.in_(ids)).group_by(Reservation.goal_id)):
        metrics[ident]["denied"]=count
    active={}
    for r,row in db.execute(select(Reservation,StepLease).outerjoin(StepLease,StepLease.reservation_id==Reservation.id)
                            .where(Reservation.goal_id.in_(ids),Reservation.slot_goal==Reservation.goal_id)):
        m=metrics[r.goal_id]
        active[r.goal_id]=[r.id,r.status,row.lease_version if row else 0]
        if r.status=="reserved":
            m["backlog"]=1
        else:
            m["active"]=1
            m["expired"]=int(bool(row and min(instant(row.expires_at),instant(row.timeout_at))<=now_at))
            m["waiting_stop"]=int(not row or r.status=="stop_unknown" or m["expired"])
    for ident in db.scalars(select(Control.goal_id).where(Control.goal_id.in_(ids),Control.waiting_key.is_not(None))):
        metrics[ident]["waiting_stop"]=1
    ready=set(db.scalars(select(Wake.goal_id).where(Wake.goal_id.in_(ids),Wake.state=="ready")))
    ready.update(db.scalars(select(BusinessEvent.goal_id).where(BusinessEvent.goal_id.in_(ids),
                BusinessEvent.processed_at.is_(None),BusinessEvent.due_at<=now_at.isoformat()).distinct()))
    bills=defaultdict(list)
    for r in db.scalars(select(CostRecord).where(CostRecord.goal_id.in_(ids))):
        bills[r.call_id].append(r)
    for r in db.scalars(select(CostCall).where(CostCall.goal_id.in_(ids))):
        billed,final=costs.statements(bills[r.id])
        if (r.status!="withdrawn" or billed) and not (final.get(r.currency) and all(final.values())):
            metrics[r.goal_id]["pending_costs"]+=1
            metrics[r.goal_id]["unpriced"]+=int(r.quote_micros is None)
    last=(select(Grant.goal_id,func.max(Grant.version).label("n")).where(Grant.goal_id.in_(ids))
          .group_by(Grant.goal_id).subquery())
    grants={g.goal_id:g for g in db.scalars(select(Grant).join(last,
             (Grant.goal_id==last.c.goal_id)&(Grant.version==last.c.n)))}
    targets={"dispatch":[],"adjustments":[]}
    state=[]
    for ident,t in tasks.items():
        if t.status not in ("todo","in_progress"):
            continue
        g=grants.get(ident)
        if not t.ai_execution_confirmed and ident not in active:
            continue
        if ident in ready and ident not in active and g and g.action=="authorized":
            metrics[ident]["backlog"]=1
        state.append([ident,t.version,t.goal_version,g.version if g else 0,active.get(ident)])
        targets["dispatch"].append(ident)
        if g and g.action=="authorized" and g.snapshot.get("level")=="bounded":
            targets["adjustments"].append(ident)
    return tasks,metrics,targets,state


def flags(db,space):
    tasks,metrics,targets,state=collect(db,space)
    switches=gates.switches(db,space)
    totals=empty()
    alerts=[]
    for key,values in metrics.items():
        for name,n in values.items():
            if name=="oldest_seconds":
                totals[name]=max(totals[name],n)
            else:
                totals[name]+=n
        for name,label in (("waiting_stop","waiting_stop"),("expired","expired"),("denied","denied"),
                           ("decisions","decision"),("unpriced","unpriced"),("backlog","backlog")):
            if values[name]:
                alerts.append(dict(number=tasks[key].number,reason=label))
    rank={"waiting_stop":0,"expired":1,"decision":2,"denied":3,"backlog":4,"unpriced":5}
    alerts.sort(key=lambda a:(rank[a["reason"]],a["number"]))
    result=dict(switches=switches,metrics=totals,alerts=alerts,
                fingerprint=digest([space.id,space.version,switches,state,targets]),
                impact={k:len(ids) for k,ids in targets.items()})
    return result,targets


def effect(row):
    return dict(version=row.version,channel=row.channel,paused=getattr(row,row.channel+"_paused"),
                interrupted=len(row.impact["targets"]),waiting=row.impact["waiting"],at=row.created_at)


class Oversight(Controls):
    def overview(self,space_id):
        space=self.require(space_id,active=False)
        result,_=flags(self.db,space)
        history=self.db.scalars(select(Gate).filter_by(space_id=space.id,owner_id=space.owner_id)
                                .order_by(Gate.version.desc()).limit(30))
        return dict(result,history=[effect(row) for row in history])

    def audit(self,space_id,number):
        space=self.require(space_id,active=False)
        tasks,metrics,_,_=collect(self.db,space,number)
        if len(tasks)!=1:
            missing()
        ident=next(iter(tasks))
        goal=self.find(space,ident)
        task=self.task(space,goal)
        if task["number"]!=number:
            missing()
        return dict(number=number,id=goal.id,task_id=goal.task_id,status=task["status"],
                    metrics=metrics[ident],timeline=trace.timeline(self.db,goal))

    def restrict(self,space_id,data):
        db=self.db
        with self._transaction():
            space=self.require(space_id)
            rec=self._receipt("limits",data.request_id,space.id,digest(data.model_dump()))
            if rec.result_id:
                previous=db.scalar(select(Gate).filter_by(id=rec.result_id,owner_id=space.owner_id,space_id=space.id))
                if not previous:
                    missing()
                return effect(previous)
            require(data.confirmed,"OWNER_CONFIRMATION","请本人核对影响并确认")
            view,targets=flags(db,space)
            scope=view["switches"]
            _version(scope["version"],data.expected_version)
            require(data.fingerprint==view["fingerprint"],"PREVIEW_CHANGED","影响范围已变化，请重新查看待停目标")
            paused=scope["paused"]
            require(paused[data.channel]!=data.paused,"LIMIT_UNCHANGED","此设置已生效")
            require(data.paused or not view["metrics"]["waiting_stop"],"STOP_REQUIRED","原端停机尚待核实")
            affected=[]
            waiting=0
            if data.paused:
                for ident in targets[data.channel]:
                    goal=self.find(space,ident)
                    plan=latest(db,goal)
                    require(plan,"PLAN_REQUIRED","需核对原计划")
                    if db.scalar(select(Control.id).filter_by(waiting_key=goal.id)):
                        continue
                    run=Run(self,space,goal,self.task(space,goal),plan)
                    waiting+=int(self.request(space,goal,run,"takeover","本人暂停本空间自动能力，转手工核对"))
                    affected.append(goal.id)
                    goal.version+=1
                    db.flush()
                    events.enqueue(db,goal,"limit_changed",rec.id)
            paused[data.channel]=data.paused
            gate=Gate(id=uid(),space_id=space.id,owner_id=space.owner_id,version=scope["version"]+1,
                      dispatch_paused=paused["dispatch"],adjustments_paused=paused["adjustments"],channel=data.channel,
                      fingerprint=data.fingerprint,impact=dict(targets=affected,waiting=waiting),created_at=now())
            db.add(gate)
            self._save(rec,space.id,gate.id)
            db.flush()
            return effect(gate)
