from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .config import settings


@lru_cache
def engine():
    return create_engine(
        settings().database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=6,
        echo=False,
        hide_parameters=True,
    )


@contextmanager
def transaction(*, vault=False, repeatable_read=False):
    with Session(vault_engine() if vault else engine(), expire_on_commit=False) as db:
        with db.begin():
            if repeatable_read:
                db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            yield db


@lru_cache
def vault_engine():
    return create_engine(
        settings().vault_database_url or settings().database_url,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=2,
        echo=False,
        hide_parameters=True,
    )
