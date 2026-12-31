"""隔离测试的同名资料。通过控制面建空间，用固定样本模拟后续阶段写入的历史记录。"""
from task_center.content06 import Revision
from task_center.core.security import Principal
from task_center.models import File, Task, TaskFile, now
from task_center.opc.service import SpaceService


OWNER = Principal("alice", "member", "成员甲")
ADMIN = Principal("admin", "admin", "管理员")
PRIVATE = "仅个人可见-样本39"
FILE_TEXT = "个人附件正文-39"


def add_private(factory, *, title=PRIVATE, customer="合成客户甲", filename="合同.txt"):
    with factory() as db:
        SpaceService(db, ADMIN).set_pilot(OWNER.id, True, 0)
        service = SpaceService(db, OWNER)
        space = service.create("个人工作室", "Asia/Shanghai", "open")
        client = service.add_customer(space["id"], customer, "customer")
        common = dict(project_id=space["project_id"], owner_team_id=space["team_id"],
                      customer_id=client["id"], assignee_id=OWNER.id, acceptor_id=OWNER.id,
                      title=title, created_by=OWNER.id, description=PRIVATE, version=1,
                      ai_confirmations={OWNER.id: {"at": now(), "instructions": "合成数据的隔离验证"}})
        for word, status in (("private", "todo"), ("private-draft", "draft"), ("private-done", "accepted")):
            db.execute(Task.__table__.insert().values(id=word, number="TC-"+word.upper(), status=status, **common))
        for ident, parent in (("direct", "private"), ("linked", None)):
            db.execute(File.__table__.insert().values(id=ident, task_id=parent, filename=filename,
                       text=FILE_TEXT, created_by=OWNER.id, shared=True, storage_key=ident,
                       ready=True, parse_status="parsed", kind="source", size=12))
        db.execute(TaskFile.__table__.insert().values(task_id="private", file_id="linked", shared=True))
        db.execute(Revision.__table__.insert().values(id="private-knowledge", version=1,
                   project_id=space["project_id"], stream="knowledge:private-done", actor_id=OWNER.id,
                   kind="knowledge", body={"source_id": "private-done", "author": OWNER.id,
                       "customer_id": client["id"], "source_version": 1, "solution": PRIVATE}))
        db.commit()
        return dict(space, customer_id=client["id"])


def leased_task(factory, *, title="团队在途样本"):
    from task_center.entrypoints.mcp.service import dispatch, issue_credential
    from test_mcp import published_task

    with factory() as db:
        cred = issue_credential(db, ADMIN, {
            "name": "隔离验收", "user_id": OWNER.id, "project_ids": ["project"],
            "scopes": ["tasks:read", "tasks:create", "tasks:claim", "tasks:write", "results:submit", "files:read"]
        })
    data = published_task({"factory": factory, "token": cred["token"], "admin": ADMIN, "alice": OWNER},
                          title=title, project_id="project", owner_team_id="team")
    lease = dispatch(cred["token"], "claim_task", {"task_id": data["id"], "expected_version": data["version"],
                                                  "request_id": "test-browser-claim"})["data"]
    return data, lease, cred["token"]


def unchanged_rows(factory):
    from sqlalchemy import text

    with factory() as db:
        return {name: [tuple(row) for row in db.execute(text(f"SELECT * FROM {name} ORDER BY id"))]
                for name in ("tasks", "task_leases", "task_events", "notification_outbox", "agent_run_requests")}
