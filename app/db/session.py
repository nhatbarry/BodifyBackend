import time

from sqlalchemy import create_engine, event
from sqlalchemy import exc as exc_module
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.server_timing import install_sql_listeners

# A hosted database behind a pooler drops connections that have been idle,
# and SQLAlchemy has no way to know: the next request checks out a socket the
# other end has already closed and fails - intermittently, only after a quiet
# spell, with an error that says nothing about pooling. Something has to check
# a connection before use; see `_ping_if_idle` below for what does.
#
# `pool_recycle` retires connections before the pooler's own idle timeout gets
# to them, so the ping rarely has to do the recovering.
engine = create_engine(
    settings.database_url,
    echo=settings.debug,
    pool_recycle=300,
)

# Instead of `pool_pre_ping`, which paid a `SELECT 1` round trip on *every*
# checkout: ping only a connection that has sat idle long enough for the
# pooler to have dropped it. A connection used a moment ago is alive; one
# that fails the ping is thrown away and the pool hands out a fresh one
# (raising DisconnectionError here is SQLAlchemy's documented retry hook).
IDLE_PING_SECONDS = 30


@event.listens_for(engine, "checkin")
def _mark_idle(dbapi_connection, connection_record):
    connection_record.info["idle_since"] = time.monotonic()


@event.listens_for(engine, "checkout")
def _ping_if_idle(dbapi_connection, connection_record, connection_proxy):
    since = connection_record.info.get("idle_since")
    if since is None or time.monotonic() - since < IDLE_PING_SECONDS:
        return
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
    except Exception as exc:  # noqa: BLE001 - any failure means a dead socket
        raise exc_module.DisconnectionError() from exc
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Counts statements and SQL time per request for the Server-Timing header.
install_sql_listeners(engine)
