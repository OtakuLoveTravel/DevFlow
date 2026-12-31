"""OPC 改造前的团队样本。只构造临时 SQLite，禁止传入外部库或订阅。"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import count
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from task_center import devices, models, services
from task_center.core import database
from task_center.core.security import Principal
from task_center.entrypoints.mcp import models as mcp_models, service as mcp
from task_center.integrations import records
from task_center.models import (
    Customer, Project, ProjectCustomer, ProjectMember, ProjectTeam, Team, TeamMember, User,
)
from task_center.services import TaskService


ADMIN = Principal("owner", "admin", "负责人")
WORKER = Principal("worker", "member", "执行人")
VIEWER = Principal("viewer", "viewer", "只读成员")
DAY = "2026-12-09"
BACKEND = Path(__file__).resolve().parents[1]
# 分别验证空库、已提交基线、归属字段添加前以及首个 OPC 迁移之前的团队库。
SAMPLES = ["empty", "0044", "0045", "0046"]


def _clock(patch):
    # 保留事件先后次序，避免等时刻的交付、退回在查询时依赖随机 ID。
    ticks = count()
    start = datetime(2026, 12, 9, 2, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            current = start + timedelta(milliseconds=next(ticks))
            return current.astimezone(tz) if tz else current.replace(tzinfo=None)

    for module in (models, services, records, mcp_models, mcp, devices):
        patch.setattr(module, "datetime", Clock)


def _migrate(path, revision):
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{path}")
    command.upgrade(cfg, revision)


def _copy(source, target):
    # SQLite backup 包含 WAL 中已提交的页。源文件始终来自本轮临时目录。
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)


def _engine(path):
    engine = create_engine(f"sqlite:///{path}")

    @event.listens_for(engine, "connect")
    def check_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    return engine


def _seed(db):
    for person in (ADMIN, WORKER, VIEWER):
        db.add(User(id=person.id, name=person.name, role=person.role, password_hash="unused"))
    db.flush()
    db.add_all([Customer(id="a", name="合成客户甲"), Customer(id="b", name="合成客户乙")])
    for key in ("solo", "team"):
        db.add(Project(id=key, name=f"合成项目 {key}"))
        db.add(Team(id=key, name=f"合成团队 {key}", manager_id=ADMIN.id))
    db.flush()
    for key in ("solo", "team"):
        db.add(ProjectTeam(project_id=key, team_id=key))
        for person in ([ADMIN] if key == "solo" else [ADMIN, WORKER]):
            role = "manager" if person == ADMIN else "member"
            db.add(ProjectMember(project_id=key, user_id=person.id, role=role))
            db.add(TeamMember(team_id=key, user_id=person.id, role="member"))
    for customer in ("a", "b"):
        db.add(ProjectCustomer(project_id="team", customer_id=customer))
    db.commit()
    # 只给旧式订阅执行范围，不提供工作台管理、代验收或其他项目的权限。
    return mcp.issue_credential(db, ADMIN, dict(
        name="合成旧订阅", user_id=WORKER.id, project_ids=["team"],
        scopes=["tasks:read", "tasks:claim", "tasks:write", "results:submit", "files:read"],
    ))["token"]


def _legacy_rows(db):
    # 0044、0045 还没有 deliveries.attribution，0046 允许留空。按历史字段生成一笔已验收交付。
    db.execute(text("""
        INSERT INTO tasks(id,number,title,type,project_id,owner_team_id,customer_id,created_by,
            assignee_id,acceptor_id,status,version,created_at,completed_at,accepted_at,fields)
        VALUES ('old','TC-OLD','旧版资料','document','team','team','b','owner','worker','owner',
            'accepted',7,'2026-11-01','2026-11-02','2026-11-02','{}')
    """))
    db.execute(text("INSERT INTO task_owners(id,task_id,user_id) VALUES ('old-owner','old','owner')"))
    db.execute(text("""
        INSERT INTO deliveries(id,task_id,version,summary,created_by,created_at,file_ids,links,worklog_ids)
        VALUES ('old-v1','old',1,'原始交付','worker','2026-11-02','[]','[]','[]')
    """))
    db.execute(text("""
        INSERT INTO task_reviews(id,task_id,delivery_id,reviewer_id,result,created_at)
        VALUES ('old-review','old','old-v1','owner','accept','2026-11-02')
    """))
    db.commit()


@pytest.fixture(scope="module", params=SAMPLES)
def team_template(request, tmp_path_factory):
    root = tmp_path_factory.mktemp("opc-baseline")
    legacy = request.param != "empty"
    sample, ready = root / "sample.db", root / "ready.db"
    _migrate(sample, request.param if legacy else "head")
    engine = _engine(sample)
    try:
        with pytest.MonkeyPatch.context() as patch, sessionmaker(engine)() as db:
            _clock(patch)
            token = _seed(db)
            if legacy:
                _legacy_rows(db)
    finally:
        engine.dispose()
    _copy(sample, ready)
    if legacy:
        _migrate(ready, "head")
        with closing(sqlite3.connect(sample)) as src:
            assert src.execute("SELECT version_num FROM alembic_version").fetchone() == (request.param,)
    return ready, token, legacy


class TeamCase:
    def __init__(self, factory, token, legacy):
        self.factory = factory
        self._token = token
        self.legacy = legacy

    def create(self, title, *, project="team", kind="development", **fields):
        with self.factory() as db:
            return TaskService(db, ADMIN).create_task(dict(
                project_id=project, owner_team_id=project, title=title, type=kind,
                assignee_id=ADMIN.id if project == "solo" else WORKER.id, acceptor_id=ADMIN.id,
                due_date="2026-12-15", acceptance_criteria="对照升级和回退说明", deliverable="升级资料包",
                **fields,
            ))

    def action(self, task, action, actor=ADMIN, **data):
        with self.factory() as db:
            return TaskService(db, actor).action(task["id"], action, dict(expected_version=task["version"], **data))

    def read(self, task, actor=WORKER):
        with self.factory() as db:
            return TaskService(db, actor).get_task(task["id"])

    def subscription(self, action, task, **data):
        return mcp.dispatch(self._token, action, {"task_id": task["id"], **data})["data"]


@pytest.fixture(params=("original", "trial", "closed"))
def team_case(team_template, tmp_path, monkeypatch, request):
    source, token, legacy = team_template
    path = tmp_path / "case.db"
    _copy(source, path)
    engine = _engine(path)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.delenv("TASK_CENTER_SUBMISSION_GATE_FILE", raising=False)
    monkeypatch.delenv("TASK_CENTER_OPC_ENABLED", raising=False)
    _clock(monkeypatch)
    try:
        if request.param != "original":
            from task_center.opc.service import SpaceService
            monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "1")
            with factory() as db:
                SpaceService(db, ADMIN).set_pilot(WORKER.id, True, 0)
                owner = SpaceService(db, WORKER)
                space = owner.create("个人资料室", "Asia/Shanghai", "setup")
                owner.add_customer(space["id"], "合成客户甲", "same-name")
                assert owner.current()["space"]["id"] == space["id"]
            if request.param == "closed":
                monkeypatch.setenv("TASK_CENTER_OPC_ENABLED", "0")
                with factory() as db:
                    assert SpaceService(db, WORKER).current() == {"enabled": False, "space": None}
        yield TeamCase(factory, token, legacy)
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            assert connection.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    finally:
        engine.dispose()
