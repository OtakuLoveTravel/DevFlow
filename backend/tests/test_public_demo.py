"""公开体验场景只用空库和合成身份。"""
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from task_center import seed
from task_center.core.database import Base
from task_center.core.security import principal_for_user
from task_center.models import Task, User, Delivery
from task_center.services import TaskService
from task_center.task_types import TASK_TYPES


def test_public_demo_exercises_five_types_and_is_safe_to_open_twice(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/demo.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(seed, "SessionLocal", factory)
    seed.seed_demo()
    with factory() as db:
        task_ids = set(db.scalars(select(Task.id)))
        assert set(db.scalars(select(Task.type))) == set(TASK_TYPES)
        assert all(user.email.endswith("@example.local") and not user.email_verified
                   for user in db.scalars(select(User)))
        admin = db.get(User, "admin")
        rows = TaskService(db, principal_for_user(admin)).list_tasks()
        assert {row["priority"] for row in rows} == {"urgent", "high", "normal", "low"}
        assert all(row["owner_ids"] for row in rows)
        assert any(t["status"] == "todo" and "claim" in t["allowed_actions"] for t in rows)
        assert any(t["status"] == "paused" and {"resume", "cancel"} <= set(t["allowed_actions"]) for t in rows)
        assert all(t["start_date"] <= t["due_date"] for t in rows)
        assert all(item.summary and item.test_evidence for item in db.scalars(select(Delivery)))
        admin.name = "已修改"
        db.commit()
    seed.seed_demo()
    with factory() as db:
        assert set(db.scalars(select(Task.id))) == task_ids
        assert db.get(User, "admin").name == "已修改"


def test_subscription_defaults_to_local_instance(monkeypatch):
    from task_center.agent_subscription import public_base
    monkeypatch.delenv("TASK_CENTER_PUBLIC_URL", raising=False)
    assert public_base() == "http://127.0.0.1:8000"
    monkeypatch.setenv("TASK_CENTER_PUBLIC_URL", "https://devflow.example.org/")
    assert public_base() == "https://devflow.example.org"
