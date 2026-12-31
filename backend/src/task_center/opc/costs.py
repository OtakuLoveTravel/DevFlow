"""单目标计量。金额使用整数微单位，预留与账单分离，不进行币种换算。"""
from collections import defaultdict
from math import ceil

from sqlalchemy import select

from task_center.models import now, uid
from task_center.opc.execution import require
from task_center.opc.goals import digest
from task_center.opc.grants import instant
from task_center.opc.models import BudgetPolicy, CostCall, CostRecord, Goal

DEFAULT = dict(version=0, mode="package", currency="CNY", max_micros=None,
               planning=None, execution=None, review=None)
MODEL_SECONDS = 60
MONEY_REASONS = ("quote_missing","money_limit","currency_mismatch","settlement_required")


def lock(db, goal):
    # SQLite 在调用者事务入口使用 BEGIN IMMEDIATE。其他存储按目标串行化预算竞争。
    db.execute(select(Goal.id).where(Goal.id==goal.id).with_for_update()).one()


def policy(db, goal):
    row = db.scalar(select(BudgetPolicy).filter_by(goal_id=goal.id).order_by(BudgetPolicy.version.desc()).limit(1))
    return dict(row.settings,version=row.version) if row else dict(DEFAULT)


def statements(rows):
    """sequence 是同调用、同来源、同币种的计量顺序，不使用回执送达时间。
    累计额包含此前所有增量。冲正撤销一条原始计量并按顺序重算，保留两条原文。
    """
    removed = {r.reverses for r in rows if r.kind=="reverse"}
    actual, final = {}, {}
    for r in sorted(rows,key=lambda r:r.sequence):
        if r.reference in removed:
            continue
        if r.kind=="cumulative":
            require(r.micros>=actual.get(r.currency,0),"BILL_CONFLICT","累计值低于已计入的金额，请先核对序号或冲正原记录")
            actual[r.currency] = r.micros
        elif r.kind=="increment":
            actual[r.currency] = actual.get(r.currency,0)+r.micros
        elif r.kind=="reverse":
            actual.setdefault(r.currency,0)
        final[r.currency] = r.final
    return actual, final


def charge_view(row):
    return {key:getattr(row,key) for key in ("call_id","source","reference","sequence","currency",
            "kind","micros","reverses","final")}


def summary(db, goal):
    p = policy(db,goal)
    calls = db.scalars(select(CostCall).filter_by(goal_id=goal.id).order_by(CostCall.created_at,CostCall.id))
    by_call = defaultdict(list)
    bills = list(db.scalars(select(CostRecord).filter_by(goal_id=goal.id)
                            .order_by(CostRecord.created_at,CostRecord.id)))
    for entry in bills:
        by_call[entry.call_id].append(entry)
    entries = []
    used, commitments, estimates = defaultdict(int), defaultdict(int), defaultdict(int)
    pending = unknown = uncertain = reserved_attempts = reserved_seconds = 0
    model_calls = model_elapsed = used_tokens = reserved_tokens = unmeasured = 0
    for row in calls:
        currency, quote = row.currency, row.quote_micros
        billed, final = statements(by_call[row.id])
        for c, amount in billed.items():
            used[c] += amount
        active = row.status in ("reserved","running")
        if active:
            reserved_seconds += row.seconds
            reserved_attempts += int(row.status=="reserved" and row.kind!="planning")
        if row.kind=="planning":
            model_calls += 1
            model_elapsed += row.elapsed
            if active:
                reserved_tokens += row.tokens
            elif row.measured_tokens is None:
                unmeasured += row.tokens
            else:
                used_tokens += row.measured_tokens
        # 已撤销的未领取预约不占用预算。已发起调用的严格额度在收到最终记录前继续保留。
        live = row.status!="withdrawn" or bool(billed)
        settled = bool(final.get(currency)) and all(final.values())
        keep = live and (active or not settled)
        hold = max(0,quote-billed.get(currency,0)) if keep and quote is not None else 0
        if live and quote is not None:
            estimates[currency] += quote
        if hold:
            commitments[currency] += hold
        if live and not settled:
            pending += 1
            unknown += int(quote is None)
            uncertain += int(quote is None or (currency in billed and billed[currency]>=(quote or 0)))
        entries.append(dict(id=row.id,source=row.source,code=row.code,kind=row.kind,retry=row.retry,
             status=row.status,policy_version=row.policy_version,currency=currency,quote_micros=quote,
             reserved_micros=hold,actual=billed,settled=settled,seconds=row.seconds,elapsed=row.elapsed,
             tokens=row.tokens,measured_tokens=row.measured_tokens,created_at=row.created_at,closed_at=row.closed_at,
             reservation_id=row.reservation_id,planning_id=row.planning_id,
             records=[dict(charge_view(r),at=r.created_at) for r in by_call[row.id]]))
    return dict(policy=p,actual=dict(used),estimates=dict(estimates),committed=commitments.get(p["currency"],0),
                commitments=dict(commitments),calls=entries,unknown=unknown,pending=pending,uncertain=uncertain,
                model_calls=model_calls,model_elapsed=model_elapsed,reserved_attempts=reserved_attempts,
                reserved_seconds=reserved_seconds,used_tokens=used_tokens,reserved_tokens=reserved_tokens,
                unmeasured_tokens=unmeasured,ledger_version=len(bills))


def money(info, kind, *, existing=False):
    p = info["policy"]
    if p["mode"]=="package":
        return "",0
    if (set(info["actual"]) | set(info["commitments"])) - {p["currency"]}:
        return "currency_mismatch",None
    quote = p[kind]
    if quote is None:
        return "quote_missing",None
    if info["uncertain"]:
        return "settlement_required",None
    used = info["actual"].get(p["currency"],0)+info["committed"]
    deficit = used+(0 if existing else quote)-p["max_micros"]
    if deficit>0 or (not existing and used>=p["max_micros"]):
        return "money_limit",max(1,deficit)
    return "",0


def category(code):
    return "review" if code=="S5" else "execution"


def can_add_check(db,goal,nodes):
    info = summary(db,goal)
    p = info["policy"]
    if p["mode"]=="package":
        return True
    if any(money(info,category(n["id"]))[0] for n in nodes):
        return False
    required = sum(p[category(n["id"])] for n in nodes)
    return required+info["actual"].get(p["currency"],0)+info["committed"] <= p["max_micros"]


def create(db,goal,info,kind,code,key,seconds,retry,*,reservation=None,planning=None,tokens=0):
    p = info["policy"]
    row = CostCall(id=uid(),goal_id=goal.id,call_key=key,kind=kind,code=code,retry=retry,
              reservation_id=reservation,planning_id=planning,source="provider" if planning else "runner",
              status="running" if planning else "reserved",policy_version=p["version"],currency=p["currency"],
              quote_micros=p[kind],seconds=seconds,tokens=tokens,elapsed=0,created_at=now())
    db.add(row)
    db.flush()
    return row


def reserve_model(db,goal,row,ordinal,tokens,packet):
    lock(db,goal)
    info = summary(db,goal)
    reason,_ = money(info,"planning")
    if reason:
        return reason
    if info["model_calls"]>=2 or info["reserved_seconds"]:
        return "model_limit"
    if info["model_elapsed"]+MODEL_SECONDS>packet["time_limit"]*60:
        return "budget"
    if info["used_tokens"]+info["unmeasured_tokens"]+tokens>packet["effective_limit"]:
        return "token_limit"
    create(db,goal,info,"planning","plan",digest([row.id,ordinal]),MODEL_SECONDS,ordinal-1,
           planning=row.id,tokens=tokens)
    return ""


def close_model(db,row,ordinal,counts):
    call = db.scalar(select(CostCall).filter_by(goal_id=row.goal_id,call_key=digest([row.id,ordinal])))
    if not call or call.status!="running":
        return
    call.closed_at,call.status = now(),"done"
    call.elapsed = max(1,ceil((instant(call.closed_at)-instant(call.created_at)).total_seconds()))
    inp = counts.get("input_tokens",counts.get("prompt_tokens"))
    out = counts.get("output_tokens",counts.get("completion_tokens"))
    total = counts.get("total_tokens")
    if inp is not None and out is not None:
        total = max(total or 0,inp+out)
    if total is not None and 0<=total<=2**53-1:
        call.measured_tokens = total
    db.flush()


def check_step(db,goal,code,current=None):
    info = summary(db,goal)
    p = info["policy"]
    if current:
        row = next((r for r in info["calls"] if r["reservation_id"]==current.id),None)
        if (not row or row["status"]!="reserved" or row["code"]!=code or row["policy_version"]!=p["version"]
                or row["quote_micros"]!=p[category(code)] or row["currency"]!=p["currency"]):
            return "cost_changed"
    if any(c["kind"]=="planning" and c["status"]=="running" for c in info["calls"]):
        return "model_busy"
    return money(info,category(code),existing=bool(current))[0]


def reserve_step(db,goal,reservation,seconds):
    lock(db,goal)
    info = summary(db,goal)
    reason,_ = money(info,category(reservation.code))
    require(not reason and not info["reserved_seconds"],"BUDGET_EXHAUSTED","额度或在途调用已变更，请重新核对")
    return create(db,goal,info,category(reservation.code),reservation.code,digest([reservation.id]),seconds,
                  reservation.retry_index,reservation=reservation.id)


def step_claimed(db,reservation):
    row = db.scalar(select(CostCall).filter_by(reservation_id=reservation.id))
    require(row and row.status=="reserved","BUDGET_EXHAUSTED","没有可领取的本次额度")
    row.status = "running"


def close_step(db,reservation):
    row = db.scalar(select(CostCall).filter_by(reservation_id=reservation.id))
    if row and row.status in ("reserved","running"):
        row.status,row.closed_at,row.elapsed = reservation.status,reservation.ended_at,reservation.elapsed
        db.flush()
