"""部署环境限定能力上限。本人只能暂停本空间能力或撤销这种暂停。"""
import os

from sqlalchemy import select

from task_center.opc.models import Gate


def current(db,space_id):
    return db.scalar(select(Gate).filter_by(space_id=space_id).order_by(Gate.version.desc()).limit(1))


def held(db,space_id,channel):
    row=current(db,space_id)
    return bool(row and (row.dispatch_paused or channel=="adjustments" and row.adjustments_paused))


def switches(db,space):
    gate=current(db,space.id)
    values={name:os.getenv("TASK_CENTER_OPC_"+key)=="1" for name,key in
            (("entry","ENABLED"),("dispatch","AUTOMATION"),("adjustments","ADJUSTMENTS"))}
    paused=dict(dispatch=bool(gate and gate.dispatch_paused),adjustments=bool(gate and gate.adjustments_paused))
    scheduler=os.getenv("TASK_CENTER_DISABLE_SCHEDULER")!="1"
    entry=values["entry"] and space.status=="active"
    dispatch=entry and scheduler and values["dispatch"] and not paused["dispatch"]
    return dict(version=gate.version if gate else 0,configured=values,scheduler=scheduler,paused=paused,
                effective=dict(entry=entry,dispatch=dispatch,
                               adjustments=dispatch and values["adjustments"] and not paused["adjustments"]))
