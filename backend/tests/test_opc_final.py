"""S6 终验边界。使用原主任务交付、评审、文件存储和主租约。"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from sqlalchemy import text

from test_api import api_ctx  # noqa: F401
from test_opc_goals import API,ok,solo  # noqa: F401
from test_opc_manual import current,operate
from test_opc_protocol import deny,linked,reserved  # noqa: F401
from test_opc_leases import claim,stop,facts
from test_opc_reports import receive,following,send,RESULTS
from test_opc_runner import order,ready,tick
from test_opc_schedule import turn
from test_opc_grants import approval,authorize,revoke
from test_opc_delivery import review,decision
from test_opc_plans import reload_goal

SUMMARY={"summary":"已完成本轮逐项核对，申请本人验收。"}


def to_step(s,index=6):
    c,g,m=reserved(s)
    step=claim(c,m)
    for _ in range(1,index):
        receive(c,step)
        step=following(s,c)
    assert step["step"]["code"]=="S"+str(index)
    return c,reload_goal(s,g),step


def seal(c,a,ack,rid="stop-6"):
    return stop(c,a,request_id=rid,outcome="completed",receipt_id=ack["receipt"]["id"])


def path_for(s,name="checklist.docx"):
    with s.factory() as db:
        key=db.scalar(text("SELECT storage_key FROM files WHERE filename=:n"),dict(n=name))
    return s.root/"files"/key


def test_s6_no_delivery_before_stop_concurrent_replay_and_no_team_messages(linked):
    s=linked
    c,g,a=to_step(s)
    ack=send(c,a,request_id="report",result=SUMMARY)
    assert send(c,a,request_id="same-data",result=SUMMARY)==ack
    assert facts(s)["active"]==1 and not facts(s)["deliveries"]
    deny("RECEIPT_REQUIRED",stop,c,a,outcome="completed",receipt_id="wrong")
    with ThreadPoolExecutor(2) as pool:
        left,right=list(pool.map(lambda _:seal(c,a,ack),[0,1]))
    assert left==right==seal(c,a,ack)
    assert seal(c,a,ack,"recheck")==left
    deny("LEASE_CONFLICT",stop,c,a,outcome="completed",receipt_id="wrong")
    result=reload_goal(s,g)
    delivery,=result["submissions"]
    assert delivery["delivery_id"]==left["delivery"]["id"]
    assert delivery["origin"]=="auto" and delivery["round"]==delivery["delivery_version"]==1
    assert delivery["authorization_version"]==a["binding"]["grant_version"]
    assert len(delivery["manifest"]["steps"])==5 and len(delivery["manifest"]["files"])==3
    assert set(delivery["evidence_index"])==set("ABC")
    assert delivery["evidence_index"]["B"]["kinds"]==["checklist","rollback"]
    assert delivery["evidence_index"]["C"]["kinds"]==["reply_draft"]
    assert set(delivery["unperformed"])=={"send","implementation","deployment","settlement"}
    assert result["task"]["status"]=="pending_review" and "review" in result["allowed_actions"]
    assert not result["task"]["ai_execution_confirmed"] and not result["authorization"]["permitted"]
    assert facts(s)["active"]==turn(s)==0 and facts(s)["deliveries"]==1
    with s.factory() as db:
        for name in ("task_reviews","notification_outbox"):
            assert not db.scalar(text("SELECT COUNT(*) FROM "+name))
        assert db.scalar(text("SELECT COUNT(*) FROM task_events WHERE action='submit'"))==1
        assert db.scalar(text("SELECT delivery_review FROM deliveries"))
        assert db.scalar(text("SELECT COUNT(*) FROM tasks"))==1



def test_original_runner_six_real_processes_then_b_only_reapproval(linked):
    s=linked
    ctx,device=ready(s)
    g=order(s,device)
    def drive(codes):
        results=[]
        for code in codes:
            assert turn(s)==1
            row=tick(ctx)
            assert row["code"]==code and row["state"]=="stopped" and row["exit_code"]==0
            assert bool(row["delivery"])==(code=="S6")
            results.append(row)
        assert len({r["session"] for r in results})==len(codes)
        pending=reload_goal(s,g)
        assert results[-1]["delivery"]["id"]==pending["submissions"][0]["delivery_id"]
        assert not pending["delivery_gaps"] and pending["task"]["status"]=="pending_review"
        assert turn(s)==0
        return pending
    first=drive(["S1","S2","S3","S4","S5","S6"])
    old=decision(first,"accept")
    returned=review(s,first,"reject",["B"])
    assert current(returned,"S3")["state"]=="returned" and current(returned,"S4")["state"]=="passed"
    assert not returned["authorization"]["permitted"] and "approve_plan" in returned["allowed_actions"]
    assert turn(s)==0 and tick(ctx)["state"]=="idle"
    approved=approval(s,returned)
    assert turn(s)==0
    again=authorize(s,approved,devices=[device])
    assert again["authorization"]["scope"]["bound"]["round"]==2
    second=drive(["S3","S5","S6"])
    two,one=second["submissions"]
    assert two["round"]==two["delivery_version"]==2 and two["changed_files"]==["checklist","rollback"]
    assert two["authorization_version"]>one["authorization_version"]
    assert one["opinion"]=="请补充备份核验与回退条件" and one["decision"]=="reject"
    assert one["manifest"]==first["submissions"][0]["manifest"]
    operate(s,second,"review",**old,fail="VERSION_CONFLICT")
    assert review(s,second)["task"]["status"]=="accepted"
    assert turn(s)==0 and tick(ctx)["state"]=="idle"
    business=ok(s.web.get(API+"/business"))
    assert business["accepted"]==business["goals"]==1 and business["deliveries"]==2
    assert facts(s)["starts"]==1 and facts(s)["attempts"]==9


@pytest.mark.parametrize("stage",["before","stopping","pending"])
def test_missing_or_replaced_output_blocks_all_three_boundaries(linked,stage):
    s=linked
    c,g,a=to_step(s)
    file=path_for(s)
    body=file.read_bytes()
    if stage!="before":
        ack=send(c,a,result=SUMMARY)
    if stage=="pending":
        seal(c,a,ack)
    if stage=="stopping":
        file.write_bytes(bytes(reversed(body)))
    else:
        file.unlink()
    if stage=="pending":
        review(s,reload_goal(s,g),fail="FILE_CHANGED")
    elif stage=="before":
        deny("FILE_CHANGED",send,c,a,result=SUMMARY)
    else:
        deny("FILE_CHANGED",seal,c,a,ack)
    snap=reload_goal(s,g)
    assert any(i["step"]=="S3" and i["code"]=="FILE_CHANGED" and i["recovery"]=="restore"
               for i in snap["delivery_gaps"])
    assert facts(s)["deliveries"]==int(stage=="pending")
    assert not ok(s.web.get(API+"/business"))["accepted"]
    file.write_bytes(body)
    assert not reload_goal(s,g)["delivery_gaps"]
    if stage=="before":
        ack=send(c,a,result=SUMMARY)
    if stage!="pending":
        seal(c,a,ack)
    assert review(s,reload_goal(s,g))["task"]["status"]=="accepted"


def test_new_material_version_after_s6_disallows_acceptance(linked):
    s=linked
    c,g,a=to_step(s)
    seal(c,a,send(c,a,result=SUMMARY))
    with s.factory() as db:
        db.execute(text("UPDATE opc_materials SET version=version+1"))
        db.commit()
    pending=reload_goal(s,g)
    assert any(i["code"]=="PLAN_MATERIAL" for i in pending["delivery_gaps"])
    review(s,pending,fail="PLAN_MATERIAL")
    assert reload_goal(s,g)["task"]["status"]=="pending_review"


def test_disagreement_incomplete_review_and_out_of_scope_submission(linked):
    s=linked
    c,g,five=to_step(s,5)
    for field,value in (("passed",False),("evidence"," ")):
        data=deepcopy(RESULTS["S5"])
        data["verdicts"]["B"][field]=value
        deny("REVIEW_INCOMPLETE",send,c,five,result=data)
    assert not facts(s)["deliveries"] and turn(s)==0
    receive(c,five)
    a=following(s,c)
    deny("STEP_RESULT",send,c,a,result=dict(**SUMMARY,version_to="2.3"))
    ack=send(c,a,result=SUMMARY)
    revoke(s,reload_goal(s,g))
    deny("STOP_REQUIRED",seal,c,a,ack)
    assert not facts(s)["deliveries"]
    stopped=stop(c,a,outcome="interrupted",receipt_id=ack["receipt"]["id"])
    assert stopped["status"]=="held_result" and not facts(s)["active"] and turn(s)==0


def test_historical_receipt_changed_since_review_is_not_submit_authority(linked):
    s=linked
    c,g,a=to_step(s)
    ack=send(c,a,result=SUMMARY)
    with s.factory() as db:
        db.execute(text("UPDATE opc_attempts SET result=json_set(result,'$.verdicts.B.passed',0) WHERE code='S5'"))
        db.commit()
    deny("EVIDENCE_CHANGED",seal,c,a,ack)
    assert not facts(s)["deliveries"] and facts(s)["active"]==1


def test_failed_submission_storage_rolls_back_every_layer(linked):
    from sqlalchemy.exc import IntegrityError
    from task_center.core.errors import AppError
    s=linked
    c,g,a=to_step(s)
    ack=send(c,a,result=SUMMARY)
    with s.factory() as db:
        db.execute(text("CREATE TRIGGER bad_receipt BEFORE INSERT ON opc_submissions "
                        "BEGIN SELECT RAISE(ABORT,'fixture fail'); END"))
        db.commit()
    with pytest.raises((IntegrityError,AppError)):
        seal(c,a,ack)
    assert not facts(s)["deliveries"] and facts(s)["active"]==1
    now=reload_goal(s,g)
    assert now["task"]["status"]=="in_progress" and current(now,"S6")["state"]=="reported"
    with s.factory() as db:
        db.execute(text("DROP TRIGGER bad_receipt"))
        db.commit()
    assert seal(c,a,ack)["delivery"]["version"]==1 and facts(s)["deliveries"]==1



def test_time_runs_out_during_final_evidence_check(linked,monkeypatch):
    from datetime import timedelta
    from task_center.opc import leases
    s=linked
    c,g,a=to_step(s)
    ack=send(c,a,result=SUMMARY)
    first=leases.clock()
    moments=iter((first,first+timedelta(seconds=181)))
    monkeypatch.setattr(leases,"clock",lambda:next(moments,first+timedelta(seconds=185)))
    deny("LEASE_CONFLICT",seal,c,a,ack)
    assert not facts(s)["deliveries"] and facts(s)["active"]==1


def test_rejected_s5_notifies_owner_without_unverified_evidence(linked):
    s=linked
    c,g,five=to_step(s,5)
    data=deepcopy(RESULTS["S5"])
    data["verdicts"]["B"]={"passed":False,"evidence":"未核验的外部结论"}
    deny("REVIEW_INCOMPLETE",send,c,five,result=data)
    gaps=reload_goal(s,g)["delivery_gaps"]
    assert "未核验的外部结论" not in str(gaps)
    assert any(i["step"]=="S5" and i["code"]=="REVIEW_INCOMPLETE" for i in gaps)
    receive(c,five)
    assert not reload_goal(s,g)["delivery_gaps"]



def test_single_document_has_its_own_index_and_still_needs_review(linked):
    from test_opc_schedule import another
    s=linked
    ctx,d=ready(s)
    g=another(s,"目录",devices=[d],sources=False,title="整理会议目录，2027年1月5日，议题 服务计划",
              criteria=["列出会议议题和日期"])
    for code in ("D1","S6"):
        assert turn(s)==1
        item=tick(ctx)
        assert item["code"]==code and item["state"]=="stopped"
    pending=reload_goal(s,g)
    row,=pending["submissions"]
    assert row["evidence_index"]==dict(A=dict(steps=["D1"],kinds=["document"],sources=False))
    assert row["delivery_id"]==item["delivery"]["id"]
    assert pending["task"]["status"]=="pending_review" and not pending["delivery_gaps"]
    assert review(s,pending)["task"]["status"]=="accepted"
