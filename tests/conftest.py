import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="didbaan-test-"))
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123:test")
os.environ.pop("GEMINI_API_KEY", None)
os.environ.pop("DATABASE_URL", None)

import jdatetime  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import demo  # noqa: E402
from didbaan.accounts import Accounts  # noqa: E402
from didbaan.db import Database  # noqa: E402
from didbaan.models import Base  # noqa: E402

PG_URL = os.environ.get("TEST_DATABASE_URL", "")
_BACKENDS = ["sqlite"] + (["postgres"] if PG_URL else [])


@pytest.fixture(scope="session")
def snap():
    return demo.snapshot()


@pytest.fixture(scope="session")
def today():
    return jdatetime.date(*demo.TODAY)


@pytest.fixture(scope="session")
def _dbs(tmp_path_factory):
    made = {}
    for name in _BACKENDS:
        url = PG_URL if name == "postgres" else f"sqlite:///{tmp_path_factory.mktemp('db')}/test.db"
        d = Database(url)
        if name == "postgres":
            with d.engine.begin() as c:
                c.execute(text("drop schema public cascade"))
                c.execute(text("create schema public"))
        d.upgrade()
        made[name] = d
    yield made
    for d in made.values():
        d.dispose()


@pytest.fixture(params=_BACKENDS)
def db(request, _dbs):
    """A migrated, empty database; every test runs on SQLite and (when TEST_DATABASE_URL is set) PostgreSQL."""
    d = _dbs[request.param]
    with d.engine.begin() as c:
        names = [t.name for t in reversed(Base.metadata.sorted_tables)]
        if d.backend == "postgresql":
            c.execute(text("truncate " + ", ".join(names) + " restart identity cascade"))
        else:                                   # children first; users and workspaces point at each other
            c.execute(text("update users set active_workspace_id = null"))
            for n in names:
                c.execute(text(f"delete from {n}"))
    return d


@pytest.fixture
def acc(db):
    return Accounts(db)
