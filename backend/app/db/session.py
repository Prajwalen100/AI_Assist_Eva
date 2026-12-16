"""Engine and session management."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional

import uuid

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: Optional[Engine] = None
_SessionFactory: Optional[sessionmaker] = None


def _build_engine(settings: Settings) -> Engine:
    url = settings.DATABASE_URL
    kwargs = {"echo": settings.DB_ECHO, "future": True, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        # Needed so Celery-eager threads and FastAPI's threadpool share one
        # in-memory/file database during tests.
        from sqlalchemy.pool import StaticPool

        kwargs.update(
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        kwargs.pop("pool_pre_ping")
    else:
        kwargs.update(pool_size=settings.DB_POOL_SIZE, max_overflow=settings.DB_MAX_OVERFLOW)

    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _record):  # noqa: ANN001
            # SQLite ignores foreign keys unless asked; the isolation tests
            # depend on them behaving like PostgreSQL.
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine(get_settings())
    return _engine


def get_session_factory() -> sessionmaker:
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(
            bind=get_engine(), autoflush=False, autocommit=False, expire_on_commit=False
        )
    return _SessionFactory


def reset_engine() -> None:
    """Test helper: drop the cached engine/session factory."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for background workers and scripts.

    The subtlety is the exit path. A failed ORM *flush* leaves the Session
    needing a rollback (``is_active`` goes False); any later statement on it,
    ``commit()`` included, raises ``PendingRollbackError``. The pipeline tasks
    catch their own exceptions and return an error payload rather than
    re-raising, so without the check below the block would exit "normally",
    this function would commit a poisoned Session, and a handled per-answer
    failure would resurface as an unhandled 500 that killed the whole sheet.

    That is not hypothetical: it discarded a completed, billed evaluation and
    left no usage row behind, so the spend was invisible on the cost
    dashboard too.

    So: commit only a Session that can be committed, and roll back loudly
    otherwise. The caller already knows its own work failed; what it must not
    get is a different exception from the context manager.
    """
    session = get_session_factory()()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    else:
        if session.is_active:
            session.commit()
        else:
            # The body swallowed a flush error. Everything staged in this
            # transaction is lost - say so, rather than failing on commit.
            logger.error(
                "session_rolled_back_after_handled_flush_error: work in this "
                "transaction was discarded. A caller caught a database error "
                "and continued; the transaction could not be committed."
            )
            session.rollback()
    finally:
        session.close()


# --------------------------------------------------------------- tenancy
#
# PostgreSQL Row Level Security (migrations 0007) reads the tenant from two
# session settings. Nothing below runs on SQLite, where the test suite lives
# and where there is no RLS to feed.
#
# The settings are applied with ``set_config(..., true)``, i.e. TRANSACTION
# scoped. That is deliberate: a connection returned to the pool carries no
# leftover tenant, so a code path that forgets to identify itself sees
# nothing instead of inheriting whoever used the connection last. The cost is
# that the setting is dropped by every COMMIT, which is why the ``after_begin``
# listener below re-applies it for the life of the Session rather than setting
# it once.

TENANT_KEY = "exameval_tenant"


def _is_postgres(session: Session) -> bool:
    bind = session.get_bind()
    return bool(bind is not None and bind.dialect.name.startswith("postgres"))


_TENANT_SQL = text(
    "SELECT set_config('app.current_college_id', :college, true), "
    "       set_config('app.current_role_name', :role, true), "
    "       set_config('app.authenticating', :auth, true)"
)


def _tenant_params(tenant) -> dict:
    college_id, role_name, authenticating = tenant
    return {
        "college": str(college_id) if college_id else "",
        "role": role_name or "",
        "auth": "on" if authenticating else "",
    }


@event.listens_for(Session, "after_begin")
def _reapply_tenant(session: Session, _transaction, connection) -> None:  # noqa: ANN001
    """Re-assert the tenant whenever a new transaction starts.

    Without this, the first ``commit()`` in a request would silently clear the
    transaction-scoped settings and every later query would return nothing.

    The statement goes to ``connection`` rather than through the Session:
    this hook runs while the Session is still provisioning that connection,
    and re-entering it raises "concurrent operations are not permitted".
    """
    tenant = session.info.get(TENANT_KEY)
    if not tenant or not connection.dialect.name.startswith("postgres"):
        return
    connection.execute(_TENANT_SQL, _tenant_params(tenant))


def set_tenant(
    session: Session,
    college_id: Optional[uuid.UUID],
    role_name: Optional[str] = None,
    *,
    authenticating: bool = False,
) -> None:
    """Bind this session to one college for the database's own checks.

    ``college_id`` of ``None`` with ``role_name='super_admin'`` is the
    cross-college administration case. ``None`` with neither is "no tenant",
    under which the policies return nothing at all.
    """
    session.info[TENANT_KEY] = (college_id, role_name, authenticating)
    if not _is_postgres(session):
        return
    # session.connection() begins a transaction if none is open, which fires
    # the listener above. If one was already open the listener has already
    # run without this tenant, so apply it here too. Re-applying is harmless:
    # set_config is idempotent.
    connection = session.connection()
    connection.execute(_TENANT_SQL, _tenant_params(session.info[TENANT_KEY]))


@contextmanager
def authenticating_scope(session: Session) -> Iterator[None]:
    """Permit the one query that has to run before a tenant is known.

    Logging in means finding a user by email, and the email does not say which
    college the user belongs to. The RLS policies on ``users`` and
    ``colleges`` admit a read while ``app.authenticating`` is set, and this is
    the only place that sets it.

    This is a deliberate, named hole rather than an accident. The threat it
    does not defend against -- application code choosing to open it -- is the
    same code that already holds the connection; what RLS is defending against
    is a missing WHERE clause elsewhere, and that is unaffected.
    """
    previous = session.info.get(TENANT_KEY)
    set_tenant(session, None, None, authenticating=True)
    try:
        yield
    finally:
        if previous is None:
            session.info.pop(TENANT_KEY, None)
            if _is_postgres(session):
                session.connection().execute(
                    text("SELECT set_config('app.authenticating', '', true)")
                )
        else:
            set_tenant(session, previous[0], previous[1], authenticating=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
