import os
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

ROOT = Path(__file__).resolve().parents[4]
DATA_DIR = Path(os.environ.get("TASK_CENTER_DATA_DIR", str(ROOT / "data"))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
for name in ("db", "files", "tmp", "snapshots", "backups"):
    (DATA_DIR / name).mkdir(exist_ok=True)

class Base(DeclarativeBase):
    pass

engine = create_engine(os.environ.get("TASK_CENTER_DATABASE_URL", f"sqlite:///{DATA_DIR}/db/task-center.sqlite3"), connect_args={"check_same_thread": False, "timeout": 5}, pool_size=8, max_overflow=4)

@event.listens_for(engine, "connect")
def pragmas(connection, _):
    cur = connection.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.execute("PRAGMA synchronous=FULL")
    cur.close()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

def get_db():
    with SessionLocal() as db:
        try:
            yield db
        except Exception:
            db.rollback()
            raise

def init_db():
    from task_center import models  # noqa: F401
    Base.metadata.create_all(engine)
