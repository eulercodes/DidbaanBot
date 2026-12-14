"""Alembic environment. Migrations run on the connection that didbaan.db.Database.upgrade passes in."""
from alembic import context

from didbaan.models import Base

target_metadata = Base.metadata


def run_migrations_online():
    connection = context.config.attributes["connection"]
    context.configure(connection=connection, target_metadata=target_metadata,
                      render_as_batch=connection.dialect.name == "sqlite", compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


run_migrations_online()
