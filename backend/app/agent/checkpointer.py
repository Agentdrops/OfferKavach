"""LangGraph checkpointer per `settings.agent_checkpointer`.

A paused investigation lives in the checkpointer until an officer decides, possibly a day
later, so production uses Postgres. The app database is reused; LangGraph's tables
(`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`) sit next
to the app tables.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from sqlalchemy.engine import make_url

from app.config import get_settings


def psycopg_conninfo(database_url: str) -> str:
    """Turn the app's SQLAlchemy URL into a plain libpq URI that psycopg accepts.

    `postgresql+psycopg://u:p@h/db` becomes `postgresql://u:p@h/db`.
    """
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        raise ValueError(
            "AGENT_CHECKPOINTER=postgres needs a PostgreSQL DATABASE_URL, "
            f"got backend {url.get_backend_name()!r}"
        )
    return url.set(drivername="postgresql").render_as_string(hide_password=False)


_SETUP_LOCK_KEY = 7_203_118_450  # arbitrary, fixed: identifies "checkpointer setup"


def build_postgres_checkpointer(database_url: str, *, max_size: int = 4) -> Any:
    """Open a pooled `PostgresSaver` and create or migrate its tables.

    `setup()` is idempotent: it creates tables with IF NOT EXISTS and applies only the
    migrations not yet recorded in `checkpoint_migrations`, so every worker start may call it.
    The pool settings are the ones `PostgresSaver` requires: autocommit (its migrations
    include CREATE INDEX CONCURRENTLY) and dict rows.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=psycopg_conninfo(database_url),
        min_size=2,  # setup holds one connection for the lock and uses another
        max_size=max_size,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    saver = PostgresSaver(pool)
    # Two workers may start together. A session advisory lock makes them run the
    # migrations one after the other instead of racing on `checkpoint_migrations`.
    with pool.connection() as lock_conn:
        lock_conn.execute("SELECT pg_advisory_lock(%s)", (_SETUP_LOCK_KEY,))
        try:
            saver.setup()
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", (_SETUP_LOCK_KEY,))
    return saver


@lru_cache
def get_checkpointer() -> Any:
    """One checkpointer per process."""
    settings = get_settings()
    if settings.agent_checkpointer == "postgres":
        return build_postgres_checkpointer(settings.database_url)
    from langgraph.checkpoint.memory import InMemorySaver

    return InMemorySaver()
