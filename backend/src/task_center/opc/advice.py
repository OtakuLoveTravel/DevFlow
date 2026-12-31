"""计划契约。模型只可在业务服务提供的必要图上增加允许的等待条件。"""
from copy import deepcopy
import json
import re

from task_center.core.errors import AppError


VERSION = re.compile(
    r"(?:版本|升级(?:至|到|前|后|为)?|起始|目标|\bversion\b|(?<![\w.])(?=v\d))"
    r"[ \t:：=]*v?(\d{1,3}(?:\.\d{1,3}){1,2})(?![\w.]|[ \t]*(?:元|万元|%))",
    re.ASCII | re.I,
)


def versions(content):
    return list(dict.fromkeys(VERSION.findall(content)))[:6]


def gap(materials):
    if not materials:
        return "source_required"
    starts = {values[0] for item in materials if (values:=versions(item.content))}
    if len(starts) > 1:
        return "version_conflict"
    return "" if starts else "version_required"


def simple(goal):
    return (len(goal.criteria)==1 and not goal.materials and
            not re.search("升级|回退|付款|外发|部署|发给|签署|upgrade|rollback|payment|deploy|send",
                          goal.title+" "+goal.criteria[0], re.I))


def short_plan(roles):
    nodes=[]
    for code, key, needs, outputs, check in (
        ("D1", "writer", [], ["document"], "check_document"),
        ("S6", "manager", ["D1"], ["manifest"], "all_evidence"),
    ):
        role=roles[key]
        nodes.append(dict(id=code, type="document", role=key, requires=needs, outputs=outputs,
                          criteria=["A"], check=check, condition="always", materials=[],
                          timeout=role["limit_minutes"], retries=1 if role["profile"]=="manual" else 2, on_failure="owner",
                          manual=role["profile"]=="manual"))
    return nodes


def affected(nodes, blocked):
    result=set(blocked)
    while True:
        more={n["id"] for n in nodes if result.intersection(n["requires"])} - result
        if not more:
            return [n["id"] for n in nodes if n["id"] in result]
        result.update(more)


def proof_map(nodes, criteria):
    return {key:[dict(step=n["id"], outputs=n["outputs"], method=n["check"])
                 for n in nodes if key in n["criteria"] and n["id"]!="S6"] for key in criteria}


def delta(previous, spec):
    before=previous.snapshot if previous else {}
    old={n["id"]:n for n in before.get("nodes",[])}
    new={n["id"]:n for n in spec["nodes"]}
    result=dict(added=list(k for k in new if k not in old), removed=list(k for k in old if k not in new),
                changed=list(k for k in new if k in old and old[k]!=new[k]))
    for k in ("role_versions","materials","cost","forbidden"):
        result[k]=dict(before=before.get(k), after=spec[k])
    return result


NODE_FIELDS=("id","role","requires","criteria","check","outputs")


def contract(spec):
    nodes=[{k:n[k] for k in NODE_FIELDS} for n in spec["nodes"]]
    return dict(goal="G", goal_version=spec["goal_version"], plan_version=spec["previous_version"],
                event="E"+str(spec["goal_version"]), intent=spec["intent"],
                reason=spec["gaps"][0]["reason"] if spec["gaps"] else "verified_path",
                sources=[f"M{i+1}" for i in range(len(spec["materials"]))],
                nodes=nodes, affected=spec["affected"], ready_candidates=spec["ready"])


def unsafe():
    raise AppError("PROPOSAL_INVALID","模型建议不符合当前可用步骤、材料或验收契约",422)


def unique(items):
    if len(dict(items)) != len(items):
        unsafe()
    return dict(items)


def validate(content, expected, base):
    """拒绝多余字段、重复键、错误类型或伪造编号。只取依赖建议，不采信模型给出的状态。"""
    try:
        obj=json.loads(content,object_pairs_hook=unique,parse_constant=lambda _:unsafe())
    except (ValueError,TypeError,RecursionError):
        unsafe()
    if not isinstance(obj,dict) or set(obj)!=set(expected):
        unsafe()
    for key,value in expected.items():
        if key!="nodes" and (type(obj[key]) is not type(value) or obj[key]!=value):
            unsafe()
    nodes=deepcopy(base["nodes"])
    if not isinstance(obj["nodes"],list) or len(obj["nodes"])!=len(nodes):
        unsafe()
    for n,row in zip(nodes,obj["nodes"]):
        if not isinstance(row,dict) or set(row)!=set(NODE_FIELDS):
            unsafe()
        n.update(row)
    return nodes
