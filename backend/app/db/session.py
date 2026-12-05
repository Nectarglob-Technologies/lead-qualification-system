"""Engine (connection pool) and sessions (units of work).

Typical use in services and scripts:

    from app.db.session import session_scope

    with session_scope() as session:
        lead = session.get(Lead, lead_id)
        lead.status = LeadStatus.READY
    # committed here; rolled back automatically if anything raised

FastAPI endpoints (Step 3) will use get_db() as a dependency instead.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """Shared connection pool for the application user (lq_app)."""
    settings = get_settings()
    return create_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,  # test connections before use (survives PC sleep / DB restart)
        pool_recycle=1800,  # refresh connections every 30 minutes
        echo=settings.db_echo,  # print SQL when DB_ECHO=true (debugging)
        connect_args={"application_name": "lead-qualification", "connect_timeout": 10},
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    # expire_on_commit=False: objects stay readable after commit (handy in APIs and scripts)
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work: commit if the block succeeds, roll back if it raises."""
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency (Step 3): one session per request, always closed afterwards."""
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()


def get_admin_engine() -> Engine:
    """Engine for the admin login (schema migrations only). Never used by the running app."""
    return create_engine(get_settings().database_admin_url, pool_pre_ping=True)
