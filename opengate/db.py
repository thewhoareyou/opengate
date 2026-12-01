"""Database engine and session management.

SQLite is deliberate: the entire system state is one file, which makes backups
`cp opengate.db backup.db` and means zero infrastructure for the HOA to run.
WAL mode allows concurrent readers while the guard interface writes entries.
"""

from datetime import datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


def localnow() -> datetime:
    """Naive server-local now. All timestamps are server-local; set TZ in deployment."""
    return datetime.now()


class Base(DeclarativeBase):
    pass


engine = create_engine(
    f"sqlite:///{settings.db_path}",
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _connection_record):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    from . import models  # noqa: F401 - ensure models are registered

    Base.metadata.create_all(engine)
