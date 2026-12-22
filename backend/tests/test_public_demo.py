"""公开体验场景只用空库和合成身份。"""
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from task_center import seed
from task_center.core.database import Base
from task_center.core.security import principal_for_user
from task_center.models import Task, User, Delivery, Customer
from task_center.services import TaskService
from task_center.task_types import TASK_TYPES


def test_public_demo_exercises_five_types_and_is_safe_to_open_twice(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/demo.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(seed, "SessionLocal", factory)
    seed.seed_demo()
    with factory() as db:
        assert list(db.scalars(select(Customer.id))) == ['demo-customer']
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


def test_demo_locale_only_affects_new_synthetic_data(tmp_path, monkeypatch):
    import re
    from task_center.models import FieldTemplate, Milestone, Project, Team, WorkLog, PlanVersion, TaskReview

    def create_demo(name):
        engine = create_engine(f"sqlite:///{tmp_path}/{name}.db")
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(seed, "SessionLocal", factory)
        seed.seed_demo()
        return factory

    monkeypatch.setenv("TASK_CENTER_DEMO_LOCALE", "en-US")
    english = create_demo("english")
    monkeypatch.delenv("TASK_CENTER_DEMO_LOCALE")
    seed.seed_demo()
    with english() as db:
        assert db.get(User, "alice").locale == "en-US"
        assert db.get(User, "alice").name == "Alice Chen"
        assert db.get(Task, "demo-task-2").title == "Fix date filters in the task list"
        assert db.get(Task, "demo-task-9").fields["channel"] == "Product feedback"
        fields = {row.id: set(row.fields) for row in db.scalars(select(Task))}
        for model, columns in [
            (Customer, ["name"]), (User, ["name", "responsibilities", "skills"]),
            (Task, ["title", "description", "acceptance_criteria", "deliverable", "blocked_reason"]),
            (Project, ["name", "description"]), (Team, ["name"]), (Milestone, ["name"]),
            (FieldTemplate, ["name"]), (WorkLog, ["note"]), (Delivery, ["summary", "test_evidence"]),
            (PlanVersion, ["reason"]), (TaskReview, ["reason"]),
        ]:
            for row in db.scalars(select(model)):
                for column in columns:
                    assert not re.search(r"[一-鿿]", str(getattr(row, column))), (model, column)

    for name in ["default", "unsupported"]:
        if name == "unsupported":
            monkeypatch.setenv("TASK_CENTER_DEMO_LOCALE", "fr-FR")
        with create_demo(name)() as db:
            assert db.get(User, "alice").name == "陈晨"
            assert db.get(User, "alice").locale is None
            assert db.get(Task, "demo-task-2").title == "修复任务列表日期筛选"
            assert fields == {row.id: set(row.fields) for row in db.scalars(select(Task))}


def test_guided_demo_requires_demo_mode_and_accepts_only_v2(tmp_path, monkeypatch):
    import pytest
    from task_center.core.errors import AppError
    from task_center.models import TaskReview

    engine = create_engine(f"sqlite:///{tmp_path}/demo-tour.db")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(seed, "SessionLocal", factory)
    monkeypatch.setenv("TASK_CENTER_SEED_DEMO", "1")
    assert not seed.reviewer_demo_available()
    seed.seed_demo()
    assert seed.reviewer_demo_available()
    monkeypatch.setenv("TASK_CENTER_SEED_DEMO", "0")
    assert not seed.reviewer_demo_available()

    with factory() as db:
        task = db.get(Task, "demo-task-2")
        assert task.status == "pending_review"
        assert db.get(Delivery, "demo-delivery-filter-v2").test_evidence
        returned = db.scalar(select(TaskReview).where(TaskReview.delivery_id == "demo-delivery-filter-v1"))
        assert returned.result == "reject" and returned.reason
        svc = TaskService(db, principal_for_user(db.get(User, "admin")))
        payload = {"expected_version": task.version, "reason": "Verified"}
        with pytest.raises(AppError) as error:
            svc.action(task.id, "accept", {**payload, "delivery_id": "demo-delivery-filter-v1", "delivery_version": 1})
        assert error.value.code == "VERSION_CONFLICT"
        svc.action(task.id, "accept", {**payload, "delivery_id": "demo-delivery-filter-v2", "delivery_version": 2})
        assert db.get(Task, task.id).status == "accepted"
        assert db.scalar(select(TaskReview).where(TaskReview.delivery_id == "demo-delivery-filter-v2")).result == "accept"
