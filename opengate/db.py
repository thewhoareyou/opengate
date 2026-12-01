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
    _migrate_additive()


def _migrate_additive() -> None:
    """Add missing columns to existing tables (SQLite ALTER TABLE ADD COLUMN).

    Only supports additive, nullable/defaulted columns — which is all this
    project ever introduces. Anything destructive would need a real migration.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in inspector.get_table_names():
                continue
            existing = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                col_type = column.type.compile(engine.dialect)
                default = ""
                if column.default is not None and hasattr(column.default, "arg"):
                    arg = column.default.arg
                    if isinstance(arg, bool):
                        default = f" DEFAULT {int(arg)}"
                    elif isinstance(arg, (int, float, str)):
                        default = f" DEFAULT '{arg}'" if isinstance(arg, str) else f" DEFAULT {arg}"
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {column.name} {col_type}{default}'))
