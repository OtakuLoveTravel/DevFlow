"""重放按已验证的目标和操作计数，不保存请求参数、标识或原文。"""
from sqlalchemy import select

from task_center.models import now,uid
from task_center.opc.models import Decision,Goal,Replay


def count(db,goal_id,operation):
    key=dict(goal_id=goal_id,operation=operation)
    row=db.scalar(select(Replay).filter_by(**key).with_for_update())
    stamp=now()
    if row:
        row.count+=1
        row.last_at=stamp
    else:
        db.add(Replay(id=uid(),**key,count=1,created_at=stamp,last_at=stamp))


def web(db,receipt,args):
    op=receipt.operation
    if op in ("answer","decision_read"):
        ident=db.scalar(select(Decision.goal_id).filter_by(id=args[0]))
    elif op in ("plan","planning","budget","bill","step","transfer_preview","transfer_decide"):
        ident=args[0]
    elif op=="goal":
        ident=receipt.result_id
    else:
        return
    if ident and db.scalar(select(Goal.id).filter_by(id=ident,space_id=receipt.space_id,owner_id=receipt.actor_id)):
        count(db,ident,op)
