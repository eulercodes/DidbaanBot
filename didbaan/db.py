"""Database connection, sessions and schema migrations."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from didbaan import config

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def normalise_url(url: str) -> str:
    """postgres:// and postgresql:// both mean the psycopg 3 driver here."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def make_engine(url: str | None = None) -> Engine:
    url = normalise_url(url or config.DATABASE_URL)
    u = make_url(url)
    kw: dict = {"future": True, "pool_pre_ping": True}
    if u.get_backend_name() == "sqlite":
        if u.database and u.database != ":memory:":
            Path(u.database).parent.mkdir(parents=True, exist_ok=True)
        kw["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kw.update(pool_size=5, max_overflow=5, pool_recycle=1800)
    eng = create_engine(url, **kw)
    if u.get_backend_name() == "sqlite":
        @event.listens_for(eng, "connect")
        def _pragmas(dbapi, _):          # foreign keys are off by default in SQLite; WAL lets readers and a writer coexist
            dbapi.isolation_level = None                 # we send BEGIN ourselves (see below)
            cur = dbapi.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            if u.database and u.database != ":memory:":
                cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

        @event.listens_for(eng, "begin")
        def _begin_immediate(conn):
            # SQLite has no row locks, so "read a row, then change it" (a debt balance, a recurring entry, the last place of
            # an invite) could interleave between two people. BEGIN IMMEDIATE takes the write lock at the start, which
            # makes every transaction run one after another. (PostgreSQL does this with row locks instead.)
            conn.exec_driver_sql("BEGIN IMMEDIATE")
    return eng


class Database:
    """An engine plus a session factory. `session()` commits on success and rolls back on any error."""

    def __init__(self, url: str | None = None, engine: Engine | None = None):
        self.engine = engine or make_engine(url)
        self.factory = sessionmaker(self.engine, expire_on_commit=False, future=True)

    @contextmanager
    def session(self):
        s: Session = self.factory()
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()

    @property
    def backend(self) -> str:
        return self.engine.url.get_backend_name()

    def upgrade(self, revision: str = "head") -> None:
        """Bring the schema to `revision` with Alembic (creates every table on a fresh database)."""
        from alembic import command
        from alembic.config import Config
        cfg = Config()
        cfg.set_main_option("script_location", str(MIGRATIONS))
        with self.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, revision)

    def ping(self) -> bool:
        from sqlalchemy import text
        with self.engine.connect() as c:
            return c.execute(text("select 1")).scalar() == 1

    def dispose(self) -> None:
        self.engine.dispose()
