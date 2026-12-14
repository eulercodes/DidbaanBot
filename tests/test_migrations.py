"""The Alembic migrations must build exactly the schema the models describe, on every supported database."""
import tempfile

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text

from didbaan.db import MIGRATIONS, Database, normalise_url
from didbaan.models import Base


def fresh(url):
    """An empty database. On PostgreSQL a schema of its own, so the other tests' tables are left alone."""
    d = Database(url)
    if d.backend != "postgresql":
        return d
    with d.engine.begin() as c:
        c.execute(text("drop schema if exists mig cascade"))
        c.execute(text("create schema mig"))
    d.dispose()
    from sqlalchemy import create_engine
    return Database(engine=create_engine(normalise_url(url), connect_args={"options": "-csearch_path=mig"}))


def urls():
    import os
    out = [f"sqlite:///{tempfile.mkdtemp()}/m.db"]
    if os.environ.get("TEST_DATABASE_URL"):
        out.append(os.environ["TEST_DATABASE_URL"])
    return out


def test_models_and_migrations_agree_and_upgrade_is_repeatable():
    for url in urls():
        d = fresh(url)
        d.upgrade()
        d.upgrade()                                   # running it again changes nothing
        with d.engine.connect() as c:
            diff = compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)
        assert diff == [], (d.backend, diff)
        assert {"users", "identities", "workspaces", "memberships", "invites", "transactions"} <= set(inspect(d.engine).get_table_names())
        d.dispose()


def test_downgrade_to_base_removes_everything():
    for url in urls():
        d = fresh(url)
        d.upgrade()
        cfg = Config()
        cfg.set_main_option("script_location", str(MIGRATIONS))
        with d.engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, "base")
        assert set(inspect(d.engine).get_table_names()) <= {"alembic_version"}
        d.dispose()


def test_foreign_keys_cascade_on_both_databases():
    for url in urls():
        d = fresh(url)
        d.upgrade()
        from sqlalchemy import select

        from didbaan.accounts import Accounts
        from didbaan.models import Category
        acc = Accounts(d)
        u, _ = acc.sign_up("telegram", 1, 1, "A")
        w = acc.create_workspace(u["id"], "x")
        acc.delete_workspace(w["id"], u["id"])
        with d.session() as s:
            assert s.scalars(select(Category)).all() == []          # the cascade removed the seeded rows
        d.dispose()


def test_url_normalisation():
    assert normalise_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalise_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalise_url("sqlite:///x.db") == "sqlite:///x.db"
