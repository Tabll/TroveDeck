from alembic import context
from sqlalchemy import create_engine

from knowledgecenter.config import settings
from knowledgecenter.models import Base

config = context.config


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name in (None, "vault")
    return True


def run_migrations():
    options = {
        "target_metadata": Base.metadata,
        "include_schemas": True,
        "include_name": include_name,
        "compare_type": True,
    }
    if context.is_offline_mode():
        context.configure(url=settings().database_url, literal_binds=True, **options)
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = create_engine(settings().database_url, hide_parameters=True)
        with engine.connect() as connection:
            context.configure(connection=connection, **options)
            with context.begin_transaction():
                context.run_migrations()


run_migrations()
